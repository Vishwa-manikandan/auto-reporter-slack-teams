"""Team management: members and invitations. Owners only."""
from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from app.api.account import normalize_email
from app.core.auth import AuthContext, get_verified_auth, require_owner
from app.core.clock import utcnow
from app.core.config import settings
from app.core.security import hash_token, new_token
from app.db.session import get_db
from app.models.account import Account, AuthSession, Invitation, LoginAttempt, Membership
from app.services import email_service

router = APIRouter()

MAX_PENDING_INVITES = 50


class InviteRequest(BaseModel):
    email: str
    role: Literal["owner", "member"] = "member"

    _email = field_validator("email")(normalize_email)


class RoleRequest(BaseModel):
    role: Literal["owner", "member"]


def _iso(value):
    return value.isoformat() + "Z" if value else None


def _pending(db: Session, org_id: int):
    return db.query(Invitation).filter(
        Invitation.organization_id == org_id,
        Invitation.accepted_at.is_(None),
        Invitation.revoked_at.is_(None),
        Invitation.expires_at > utcnow(),
    )


def _member(db: Session, org_id: int, membership_id: int) -> Membership:
    membership = db.query(Membership).filter(Membership.id == membership_id, Membership.organization_id == org_id).first()
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    return membership


def _owner_count(db: Session, org_id: int) -> int:
    return db.query(Membership).filter(Membership.organization_id == org_id, Membership.role == "owner").count()


@router.get("")
def team(ctx: AuthContext = Depends(get_verified_auth), db: Session = Depends(get_db)):
    """Everyone in the organization can see who else is in it; only owners see pending invites."""
    members = (
        db.query(Membership, Account)
        .join(Account, Account.id == Membership.account_id)
        .filter(Membership.organization_id == ctx.organization_id)
        .order_by(Membership.id.asc())
        .all()
    )
    body = {
        "can_manage": ctx.is_owner,
        "members": [
            {
                "id": m.id,
                "name": a.name,
                "email": a.email,
                "role": m.role,
                "joined_at": _iso(m.created_at),
                "is_you": a.id == ctx.account.id,
            }
            for m, a in members
        ],
        "invites": [],
    }
    if ctx.is_owner:
        body["invites"] = [
            {
                "id": i.id,
                "email": i.email,
                "role": i.role,
                "invited_by": i.invited_by.name if i.invited_by else None,
                "expires_at": _iso(i.expires_at),
            }
            for i in _pending(db, ctx.organization_id).order_by(Invitation.id.desc()).all()
        ]
    return body


@router.post("/invites", status_code=status.HTTP_201_CREATED)
def invite(payload: InviteRequest, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    org_id = ctx.organization_id
    already = (
        db.query(Membership)
        .join(Account, Account.id == Membership.account_id)
        .filter(Membership.organization_id == org_id, Account.email == payload.email)
        .first()
    )
    if already:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{payload.email} is already on the team")

    key = f"invite:{org_id}"
    since = utcnow() - timedelta(hours=1)
    if db.query(LoginAttempt).filter(LoginAttempt.key == key, LoginAttempt.created_at >= since).count() >= 30:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many invitations sent this hour. Try again later.")
    if _pending(db, org_id).count() >= MAX_PENDING_INVITES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Too many pending invitations. Cancel some first.")

    # A new invite to the same address replaces the old one, so only the latest link works.
    now = utcnow()
    _pending(db, org_id).filter(Invitation.email == payload.email).update(
        {Invitation.revoked_at: now}, synchronize_session=False
    )
    token = new_token()
    invitation = Invitation(
        organization_id=org_id,
        email=payload.email,
        role=payload.role,
        token_hash=hash_token(token),
        invited_by_id=ctx.account.id,
        created_at=now,
        expires_at=now + timedelta(days=settings.INVITE_TTL_DAYS),
    )
    db.add_all([invitation, LoginAttempt(key=key)])
    db.commit()

    sent = True
    try:
        email_service.send(email_service.invite_email(payload.email, ctx.account.name, ctx.organization.name, token))
    except email_service.EmailError:
        sent = False
    return {
        "id": invitation.id,
        "email": invitation.email,
        "role": invitation.role,
        "email_sent": sent,
        # The owner can share the link themselves when email isn't set up or failed.
        "link": None if (sent and email_service.delivery_configured()) else email_service.link("/invite?token=" + token),
    }


@router.delete("/invites/{invite_id}")
def cancel_invite(invite_id: int, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    invitation = _pending(db, ctx.organization_id).filter(Invitation.id == invite_id).first()
    if invitation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found")
    invitation.revoked_at = utcnow()
    db.commit()
    return {"ok": True}


@router.patch("/members/{membership_id}")
def change_role(membership_id: int, payload: RoleRequest, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    membership = _member(db, ctx.organization_id, membership_id)
    if membership.role == "owner" and payload.role != "owner" and _owner_count(db, ctx.organization_id) <= 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An organization needs at least one owner. Make someone else an owner first.")
    membership.role = payload.role
    db.commit()
    return {"id": membership.id, "role": membership.role}


@router.delete("/members/{membership_id}")
def remove_member(membership_id: int, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    membership = _member(db, ctx.organization_id, membership_id)
    if membership.role == "owner" and _owner_count(db, ctx.organization_id) <= 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An organization needs at least one owner. Make someone else an owner first.")
    # Sign them out of this organization straight away.
    db.query(AuthSession).filter(
        AuthSession.account_id == membership.account_id,
        AuthSession.organization_id == ctx.organization_id,
        AuthSession.revoked_at.is_(None),
    ).update({AuthSession.revoked_at: utcnow()}, synchronize_session=False)
    db.delete(membership)
    db.commit()
    return {"ok": True}
