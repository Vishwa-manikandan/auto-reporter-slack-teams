"""Request authentication for customer-facing endpoints.

Browsers authenticate with an HttpOnly session cookie. Requests that change
data must also send the session's CSRF token in the ``X-CSRF-Token`` header,
so a third-party page cannot act with the user's cookie.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import settings
from app.core.security import hash_token
from app.db.session import get_db
from app.models.account import Account, AuthSession, Membership, Organization

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "X-CSRF-Token"
# Refresh last_seen_at at most this often, to avoid a database write per request.
_TOUCH_INTERVAL = timedelta(minutes=5)


@dataclass
class AuthContext:
    session: AuthSession
    account: Account
    organization: Organization
    role: str

    @property
    def organization_id(self) -> int:
        return self.organization.id

    @property
    def email_verified(self) -> bool:
        return self.account.email_verified_at is not None

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"


def _unauthorized(detail: str = "Sign in to continue") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def load_session(request: Request, db: Session) -> AuthSession | None:
    token = request.cookies.get(settings.SESSION_COOKIE_NAME)
    if not token:
        return None
    session = db.query(AuthSession).filter(AuthSession.token_hash == hash_token(token)).first()
    now = utcnow()
    if not session or session.revoked_at is not None or session.expires_at <= now:
        return None
    return session


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    session = load_session(request, db)
    if session is None:
        raise _unauthorized()

    account = session.account
    if account is None or not account.is_active:
        raise _unauthorized()

    membership = (
        db.query(Membership)
        .filter(Membership.account_id == account.id, Membership.organization_id == session.organization_id)
        .first()
    )
    if membership is None:
        raise _unauthorized("You no longer have access to this organization")

    if request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent, session.csrf_token):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing or invalid CSRF token")

    now = utcnow()
    if now - session.last_seen_at > _TOUCH_INTERVAL:
        session.last_seen_at = now
        db.commit()

    return AuthContext(session=session, account=account, organization=membership.organization, role=membership.role)


def get_verified_auth(ctx: AuthContext = Depends(get_auth)) -> AuthContext:
    """Like get_auth, but the account must have confirmed its email address."""
    if settings.REQUIRE_EMAIL_VERIFICATION and not ctx.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Confirm your email address first. Check your inbox for the link, or send a new one.",
        )
    return ctx


def require_owner(ctx: AuthContext = Depends(get_verified_auth)) -> AuthContext:
    if not ctx.is_owner:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only an owner of this organization can do that")
    return ctx
