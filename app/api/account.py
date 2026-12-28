"""Accounts: sign up, sign in, email verification, password reset, invitations."""
from __future__ import annotations

import logging
import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.auth import AuthContext, get_auth, load_session
from app.core.clock import utcnow
from app.core.config import settings
from app.core.security import burn_password_check, hash_password, hash_token, new_token, verify_password
from app.db.session import get_db
from app.models.account import (
    Account,
    AccountToken,
    AuthSession,
    Invitation,
    LoginAttempt,
    Membership,
    Organization,
)
from app.models.channel import Channel
from app.models.message import Message
from app.services import email_service

logger = logging.getLogger("auto_reporter.account")
router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
MIN_PASSWORD = 10
MAX_PASSWORD = 256
LOGIN_FAILED = "Email or password is incorrect"


def normalize_email(value: str) -> str:
    email = (value or "").strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address")
    return email


def check_password(value: str) -> str:
    if len(value) < MIN_PASSWORD:
        raise ValueError(f"Password must be at least {MIN_PASSWORD} characters")
    if len(value) > MAX_PASSWORD:
        raise ValueError(f"Password must be at most {MAX_PASSWORD} characters")
    return value


def _required(value: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ValueError("This field is required")
    return value


class SignupRequest(BaseModel):
    email: str
    password: str
    name: str = Field(min_length=1, max_length=120)
    organization_name: str = Field(min_length=1, max_length=120)
    # The browser's time zone, so schedules and dates are right from the start.
    timezone: str | None = Field(default=None, max_length=64)

    _email = field_validator("email")(normalize_email)
    _password = field_validator("password")(check_password)
    _names = field_validator("name", "organization_name")(_required)


class DeleteAccountRequest(BaseModel):
    password: str = Field(max_length=MAX_PASSWORD)


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=MAX_PASSWORD)


class TokenRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ForgotRequest(BaseModel):
    email: str = Field(max_length=254)


class ResetRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str

    _password = field_validator("password")(check_password)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=MAX_PASSWORD)
    new_password: str

    _password = field_validator("new_password")(check_password)


class ProfileRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    _name = field_validator("name")(_required)


class SwitchRequest(BaseModel):
    organization_id: int


class AcceptInviteRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    # Only for someone who doesn't have an account yet.
    name: str | None = Field(default=None, max_length=120)
    password: str | None = None


# --- helpers -----------------------------------------------------------------


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _throttle(db: Session, keys: list[str], limit: int, minutes: int, message: str) -> None:
    """Raise 429 if any key has ``limit`` or more attempts in the window."""
    since = utcnow() - timedelta(minutes=minutes)
    for key in keys:
        count = db.query(LoginAttempt).filter(LoginAttempt.key == key, LoginAttempt.created_at >= since).count()
        if count >= limit:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=message)


def _record(db: Session, keys: list[str]) -> None:
    db.add_all([LoginAttempt(key=key) for key in keys])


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


def _revoke_sessions(db: Session, account_id: int, keep: int | None = None) -> None:
    query = db.query(AuthSession).filter(AuthSession.account_id == account_id, AuthSession.revoked_at.is_(None))
    if keep is not None:
        query = query.filter(AuthSession.id != keep)
    query.update({AuthSession.revoked_at: utcnow()}, synchronize_session=False)


def _issue_token(db: Session, account: Account, purpose: str, ttl: timedelta) -> str:
    """Create a single-use token; older unused tokens for the same purpose stop working."""
    now = utcnow()
    db.query(AccountToken).filter(
        AccountToken.account_id == account.id, AccountToken.purpose == purpose, AccountToken.used_at.is_(None)
    ).update({AccountToken.used_at: now}, synchronize_session=False)
    token = new_token()
    db.add(AccountToken(account_id=account.id, purpose=purpose, token_hash=hash_token(token), created_at=now, expires_at=now + ttl))
    return token


def _consume_token(db: Session, token: str, purpose: str, expired_message: str) -> Account:
    row = (
        db.query(AccountToken)
        .filter(AccountToken.token_hash == hash_token(token), AccountToken.purpose == purpose)
        .first()
    )
    if row is None or row.used_at is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This link is invalid or has already been used.")
    if row.expires_at <= utcnow():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=expired_message)
    account = db.get(Account, row.account_id)
    if account is None or not account.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This link is invalid or has already been used.")
    row.used_at = utcnow()
    return account


def _send(email: email_service.Email) -> bool:
    try:
        email_service.send(email)
        return True
    except email_service.EmailError:
        return False


def _send_verification(db: Session, account: Account) -> bool:
    token = _issue_token(db, account, "verify", timedelta(hours=settings.VERIFY_TOKEN_TTL_HOURS))
    db.commit()
    return _send(email_service.verification_email(account.email, account.name, token))


def _organizations(db: Session, account_id: int) -> list[dict]:
    rows = (
        db.query(Membership)
        .filter(Membership.account_id == account_id)
        .order_by(Membership.id.asc())
        .all()
    )
    return [{"id": m.organization_id, "name": m.organization.name, "role": m.role} for m in rows]


def _me(db: Session, account: Account, organization: Organization, role: str, session: AuthSession) -> dict:
    return {
        "account": {
            "id": account.id,
            "email": account.email,
            "name": account.name,
            "email_verified": account.email_verified_at is not None,
        },
        "organization": {"id": organization.id, "name": organization.name, "role": role, "timezone": organization.timezone},
        "organizations": _organizations(db, account.id),
        "verification_required": settings.REQUIRE_EMAIL_VERIFICATION,
        "csrf_token": session.csrf_token,
    }


def _live_invitation(db: Session, token: str) -> Invitation:
    invitation = db.query(Invitation).filter(Invitation.token_hash == hash_token(token)).first()
    if invitation is None or invitation.revoked_at is not None or invitation.accepted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This invitation is no longer valid. Ask for a new one.")
    if invitation.expires_at <= utcnow():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="This invitation has expired. Ask for a new one.")
    return invitation


def _join(db: Session, account: Account, invitation: Invitation) -> Membership:
    """Add the account to the invitation's organization. Following the emailed link proves the address."""
    now = utcnow()
    membership = (
        db.query(Membership)
        .filter(Membership.account_id == account.id, Membership.organization_id == invitation.organization_id)
        .first()
    )
    if membership is None:
        membership = Membership(account_id=account.id, organization_id=invitation.organization_id, role=invitation.role)
        db.add(membership)
    invitation.accepted_at = now
    if account.email_verified_at is None:
        account.email_verified_at = now
    db.flush()
    return membership


# --- sign up / sign in ---------------------------------------------------------


@router.post("/signup", status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    if not settings.ALLOW_SIGNUP:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sign-up is closed. Ask your admin for an invite.")
    ip_key = f"signup-ip:{_client_ip(request)}"
    _throttle(db, [ip_key], 20, 60, "Too many sign-ups from this network. Try again later.")
    if db.query(Account).filter(Account.email == payload.email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists. Sign in instead.")

    from app.services.scheduler import zone

    tz = zone(payload.timezone).key if payload.timezone else "UTC"
    organization = Organization(name=payload.organization_name, timezone=tz)
    account = Account(email=payload.email, name=payload.name, password_hash=hash_password(payload.password))
    db.add_all([organization, account])
    try:
        db.flush()
        db.add(Membership(account_id=account.id, organization_id=organization.id, role="owner"))
        _record(db, [ip_key])
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists. Sign in instead.")

    sent = _send_verification(db, account)
    session = _start_session(db, response, request, account, organization.id)
    body = _me(db, account, organization, "owner", session)
    body["verification_email_sent"] = sent
    return body


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    email = (payload.email or "").strip().lower()
    keys = [f"email:{email}", f"ip:{_client_ip(request)}"]
    _throttle(
        db, keys, settings.LOGIN_MAX_FAILURES, settings.LOGIN_WINDOW_MINUTES,
        f"Too many failed sign-ins. Try again in {settings.LOGIN_WINDOW_MINUTES} minutes.",
    )

    account = db.query(Account).filter(Account.email == email).first()
    if account is None:
        burn_password_check(payload.password)
        ok = False
    else:
        ok = account.is_active and verify_password(payload.password, account.password_hash)

    if not ok:
        _record(db, keys)
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=LOGIN_FAILED)

    membership = db.query(Membership).filter(Membership.account_id == account.id).order_by(Membership.id.asc()).first()
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is not part of any organization")

    db.query(LoginAttempt).filter(LoginAttempt.key == keys[0]).delete()
    session = _start_session(db, response, request, account, membership.organization_id)
    return _me(db, account, membership.organization, membership.role, session)


@router.post("/logout")
def logout(response: Response, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    ctx.session.revoked_at = utcnow()
    db.commit()
    response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def me(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    return _me(db, ctx.account, ctx.organization, ctx.role, ctx.session)


@router.post("/switch")
def switch_organization(payload: SwitchRequest, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    membership = (
        db.query(Membership)
        .filter(Membership.account_id == ctx.account.id, Membership.organization_id == payload.organization_id)
        .first()
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    ctx.session.organization_id = membership.organization_id
    db.commit()
    return _me(db, ctx.account, membership.organization, membership.role, ctx.session)


@router.post("/delete")
def delete_account(payload: DeleteAccountRequest, response: Response, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Delete this account. Organizations where it is the only member are deleted with it."""
    from app.models.oauth_state import OAuthState
    from app.services.data_lifecycle import delete_organization

    account = ctx.account
    if not verify_password(payload.password, account.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Your password is incorrect")
    memberships = db.query(Membership).filter(Membership.account_id == account.id).all()
    solo, blocked = [], []
    for membership in memberships:
        others = db.query(Membership).filter(
            Membership.organization_id == membership.organization_id, Membership.account_id != account.id
        )
        if others.count() == 0:
            solo.append(membership.organization_id)
        elif membership.role == "owner" and others.filter(Membership.role == "owner").count() == 0:
            blocked.append(membership.organization.name)
    if blocked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You're the only owner of " + ", ".join(blocked) + ". Make someone else an owner first, or delete the organization.",
        )
    for org_id in solo:
        delete_organization(db, org_id)
    db.query(OAuthState).filter(OAuthState.account_id == account.id).delete(synchronize_session=False)
    db.query(AccountToken).filter(AccountToken.account_id == account.id).delete(synchronize_session=False)
    db.query(AuthSession).filter(AuthSession.account_id == account.id).delete(synchronize_session=False)
    db.query(Membership).filter(Membership.account_id == account.id).delete(synchronize_session=False)
    db.query(LoginAttempt).filter(LoginAttempt.key.in_([f"email:{account.email}", f"reset:{account.email}"])).delete(synchronize_session=False)
    db.query(Invitation).filter(Invitation.invited_by_id == account.id).update({Invitation.invited_by_id: None}, synchronize_session=False)
    from app.models.schedule import ReportSchedule

    db.query(ReportSchedule).filter(ReportSchedule.created_by_id == account.id).update({ReportSchedule.created_by_id: None}, synchronize_session=False)
    db.query(Account).filter(Account.id == account.id).delete(synchronize_session=False)
    db.commit()
    response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/")
    return {"ok": True, "deleted_organizations": len(solo)}


# --- email verification --------------------------------------------------------


@router.post("/verify")
def verify_email(payload: TokenRequest, request: Request, db: Session = Depends(get_db)):
    """Public: the link in the email works even in a browser that isn't signed in."""
    account = _consume_token(db, payload.token, "verify", "This link has expired. Sign in and send a new one.")
    if account.email_verified_at is None:
        account.email_verified_at = utcnow()
    db.commit()
    session = load_session(request, db)
    return {"ok": True, "email": account.email, "signed_in": bool(session and session.account_id == account.id)}


@router.post("/verify/resend")
def resend_verification(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    if ctx.email_verified:
        return {"ok": True, "already_verified": True}
    key = f"verify:{ctx.account.id}"
    _throttle(db, [key], 5, 60, "You've asked for several emails already. Check your spam folder, or try again in an hour.")
    _record(db, [key])
    db.commit()
    if not _send_verification(db, ctx.account):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="We couldn't send the email. Try again in a few minutes.")
    return {"ok": True, "sent_to": ctx.account.email}


# --- passwords -----------------------------------------------------------------


@router.post("/password/forgot")
def forgot_password(payload: ForgotRequest, request: Request, db: Session = Depends(get_db)):
    """Always answers the same way, so it can't be used to find out who has an account."""
    email = (payload.email or "").strip().lower()
    keys = [f"reset:{email}", f"reset-ip:{_client_ip(request)}"]
    _throttle(db, keys[:1], 5, 60, "We've sent several reset emails already. Check your spam folder, or try again in an hour.")
    _throttle(db, keys[1:], 30, 60, "Too many requests from this network. Try again later.")
    _record(db, keys)
    db.commit()
    account = db.query(Account).filter(Account.email == email).first()
    if account is not None and account.is_active:
        token = _issue_token(db, account, "reset", timedelta(minutes=settings.RESET_TOKEN_TTL_MINUTES))
        db.commit()
        _send(email_service.reset_email(account.email, account.name, token))
    return {"ok": True}


@router.post("/password/reset")
def reset_password(payload: ResetRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    account = _consume_token(db, payload.token, "reset", "This reset link has expired. Ask for a new one.")
    account.password_hash = hash_password(payload.password)
    # They proved they read this mailbox.
    if account.email_verified_at is None:
        account.email_verified_at = utcnow()
    _revoke_sessions(db, account.id)
    db.query(LoginAttempt).filter(LoginAttempt.key == f"email:{account.email}").delete()
    membership = db.query(Membership).filter(Membership.account_id == account.id).order_by(Membership.id.asc()).first()
    db.commit()
    if membership is None:
        return {"ok": True, "signed_in": False}
    session = _start_session(db, response, request, account, membership.organization_id)
    body = _me(db, account, membership.organization, membership.role, session)
    body["signed_in"] = True
    return body


@router.post("/password/change")
def change_password(payload: ChangePasswordRequest, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    key = f"change:{ctx.account.id}"
    _throttle(db, [key], settings.LOGIN_MAX_FAILURES, settings.LOGIN_WINDOW_MINUTES, "Too many attempts. Try again later.")
    if not verify_password(payload.current_password, ctx.account.password_hash):
        _record(db, [key])
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Your current password is incorrect")
    ctx.account.password_hash = hash_password(payload.new_password)
    _revoke_sessions(db, ctx.account.id, keep=ctx.session.id)
    db.commit()
    return {"ok": True}


@router.patch("/profile")
def update_profile(payload: ProfileRequest, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    ctx.account.name = payload.name
    db.commit()
    return _me(db, ctx.account, ctx.organization, ctx.role, ctx.session)


# --- invitations -----------------------------------------------------------------


@router.get("/invites/{token}")
def preview_invite(token: str, request: Request, db: Session = Depends(get_db)):
    invitation = _live_invitation(db, token)
    session = load_session(request, db)
    signed_in_as = session.account.email if session and session.account else None
    return {
        "organization": invitation.organization.name,
        "email": invitation.email,
        "role": invitation.role,
        "invited_by": invitation.invited_by.name if invitation.invited_by else None,
        "has_account": db.query(Account).filter(Account.email == invitation.email).first() is not None,
        "signed_in_as": signed_in_as,
    }


@router.post("/invites/accept")
def accept_invite(payload: AcceptInviteRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    invitation = _live_invitation(db, payload.token)
    account = db.query(Account).filter(Account.email == invitation.email).first()

    if account is not None:
        # An existing person must prove it's them by being signed in.
        session = load_session(request, db)
        if session is None or session.account_id != account.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Sign in as {invitation.email} to accept this invitation.",
            )
        membership = _join(db, account, invitation)
        session.organization_id = invitation.organization_id
        db.commit()
        return _me(db, account, membership.organization or invitation.organization, membership.role, session)

    if not payload.name or not payload.name.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter your name")
    try:
        check_password(payload.password or "")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    account = Account(email=invitation.email, name=payload.name.strip()[:120], password_hash=hash_password(payload.password))
    db.add(account)
    try:
        db.flush()
        membership = _join(db, account, invitation)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists. Sign in instead.")
    session = _start_session(db, response, request, account, invitation.organization_id)
    return _me(db, account, invitation.organization, membership.role, session)


# --- guided setup ------------------------------------------------------------------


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
        "email_verified": ctx.email_verified or not settings.REQUIRE_EMAIL_VERIFICATION,
        "email_delivery": "smtp" if email_service.delivery_configured() else "console",
        "role": ctx.role,
        "slack_app_configured": bool(
            settings.SLACK_CLIENT_ID and settings.SLACK_CLIENT_SECRET and settings.SLACK_REDIRECT_URI
            and settings.TOKEN_ENCRYPTION_KEY
        ),
        "slack_connected": workspace is not None,
        "workspace_name": workspace.name if workspace else None,
        "workspace_id": workspace.id if workspace else None,
        "channels_selected": [{"id": c.id, "name": c.name} for c in selected],
        "messages_synced": synced,
        "reports": tenancy.reports(db, org).count(),
    }
