"""Sign up, sign in, sign out and the current account."""
from __future__ import annotations

import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.auth import AuthContext, get_auth
from app.core.clock import utcnow
from app.core.config import settings
from app.core.security import burn_password_check, hash_password, hash_token, new_token, verify_password
from app.db.session import get_db
from app.models.account import Account, AuthSession, LoginAttempt, Membership, Organization
from app.models.channel import Channel
from app.models.message import Message

router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
MIN_PASSWORD = 10
MAX_PASSWORD = 256
LOGIN_FAILED = "Email or password is incorrect"


def _normalize_email(value: str) -> str:
    email = (value or "").strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address")
    return email


def _check_password(value: str) -> str:
    if len(value) < MIN_PASSWORD:
        raise ValueError(f"Password must be at least {MIN_PASSWORD} characters")
    if len(value) > MAX_PASSWORD:
        raise ValueError(f"Password must be at most {MAX_PASSWORD} characters")
    return value


class SignupRequest(BaseModel):
    email: str
    password: str
    name: str = Field(min_length=1, max_length=120)
    organization_name: str = Field(min_length=1, max_length=120)

    _email = field_validator("email")(_normalize_email)
    _password = field_validator("password")(_check_password)

    @field_validator("name", "organization_name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field is required")
        return value


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=MAX_PASSWORD)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _too_many_failures(db: Session, keys: list[str]) -> bool:
    since = utcnow() - timedelta(minutes=settings.LOGIN_WINDOW_MINUTES)
    for key in keys:
        count = db.query(LoginAttempt).filter(LoginAttempt.key == key, LoginAttempt.created_at >= since).count()
        if count >= settings.LOGIN_MAX_FAILURES:
            return True
    return False


def _start_session(db: Session, response: Response, request: Request, account: Account, organization_id: int) -> AuthSession:
    token = new_token()
    now = utcnow()
    session = AuthSession(
        token_hash=hash_token(token),
        csrf_token=new_token(),
        account_id=account.id,
        organization_id=organization_id,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=settings.SESSION_TTL_HOURS),
        user_agent=(request.headers.get("user-agent") or "")[:255],
    )
    account.last_login_at = now
    db.add(session)
    db.commit()
    response.set_cookie(
        settings.SESSION_COOKIE_NAME,
        token,
        max_age=settings.SESSION_TTL_HOURS * 3600,
        httponly=True,
        secure=settings.SESSION_COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    return session


def _me(ctx_account: Account, organization: Organization, role: str, session: AuthSession) -> dict:
    return {
        "account": {"id": ctx_account.id, "email": ctx_account.email, "name": ctx_account.name},
        "organization": {"id": organization.id, "name": organization.name, "role": role},
        "csrf_token": session.csrf_token,
    }


@router.post("/signup", status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    if not settings.ALLOW_SIGNUP:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sign-up is closed. Ask your admin for an invite.")
    if db.query(Account).filter(Account.email == payload.email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists")

    organization = Organization(name=payload.organization_name)
    account = Account(email=payload.email, name=payload.name, password_hash=hash_password(payload.password))
    db.add_all([organization, account])
    try:
        db.flush()
        db.add(Membership(account_id=account.id, organization_id=organization.id, role="owner"))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists")

    session = _start_session(db, response, request, account, organization.id)
    return _me(account, organization, "owner", session)


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    email = (payload.email or "").strip().lower()
    keys = [f"email:{email}", f"ip:{_client_ip(request)}"]
    if _too_many_failures(db, keys):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed sign-ins. Try again in {settings.LOGIN_WINDOW_MINUTES} minutes.",
        )

    account = db.query(Account).filter(Account.email == email).first()
    if account is None:
        burn_password_check(payload.password)
        ok = False
    else:
        ok = account.is_active and verify_password(payload.password, account.password_hash)

    if not ok:
        db.add_all([LoginAttempt(key=key) for key in keys])
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=LOGIN_FAILED)

    membership = (
        db.query(Membership).filter(Membership.account_id == account.id).order_by(Membership.id.asc()).first()
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is not part of any organization")

    db.query(LoginAttempt).filter(LoginAttempt.key == keys[0]).delete()
    session = _start_session(db, response, request, account, membership.organization_id)
    return _me(account, membership.organization, membership.role, session)


@router.post("/logout")
def logout(response: Response, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    ctx.session.revoked_at = utcnow()
    db.commit()
    response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def me(ctx: AuthContext = Depends(get_auth)):
    return _me(ctx.account, ctx.organization, ctx.role, ctx.session)


@router.get("/setup")
def setup_status(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Where this organization is in getting set up, for the guided setup screen."""
    org = ctx.organization_id
    workspace = tenancy.connected_workspace(db, org)
    selected = tenancy.channels(db, org).filter(Channel.is_selected.is_(True)).all()
    synced = 0
    if selected:
        synced = db.query(Message).filter(Message.channel_id.in_([c.id for c in selected])).count()
    return {
        "slack_app_configured": bool(
            settings.SLACK_CLIENT_ID and settings.SLACK_CLIENT_SECRET and settings.SLACK_REDIRECT_URI
            and settings.TOKEN_ENCRYPTION_KEY
        ),
        "slack_connected": workspace is not None,
        "workspace_name": workspace.name if workspace else None,
        "channels_selected": [{"id": c.id, "name": c.name} for c in selected],
        "messages_synced": synced,
        "reports": tenancy.reports(db, org).count(),
    }
