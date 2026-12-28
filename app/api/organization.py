"""Organization settings, data export and deletion. Owners only, except reading settings."""
from __future__ import annotations

import json
from datetime import date

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.auth import AuthContext, get_verified_auth, require_owner
from app.core.config import settings
from app.core.security import verify_password
from app.db.session import get_db
from app.models.schedule import ReportSchedule
from app.models.workspace import Workspace
from app.services import scheduler
from app.services.data_lifecycle import delete_organization, export_organization
from app.services.encryption_service import EncryptionService

router = APIRouter()


def _valid_zone(value: str) -> str:
    value = (value or "").strip()
    if scheduler.zone(value).key != value:
        raise ValueError("Choose a time zone from the list")
    return value


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    timezone: str | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value):
        if value is not None and not value.strip():
            raise ValueError("Enter a name")
        return value.strip() if value else value

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value):
        return _valid_zone(value) if value is not None else value


class DeleteOrganizationRequest(BaseModel):
    confirm_name: str = Field(max_length=120)
    password: str = Field(max_length=256)


def _settings(ctx: AuthContext) -> dict:
    org = ctx.organization
    return {"id": org.id, "name": org.name, "timezone": org.timezone, "can_manage": ctx.is_owner}


@router.get("")
def get_settings(ctx: AuthContext = Depends(get_verified_auth)):
    return _settings(ctx)


@router.patch("")
def update_settings(payload: OrganizationUpdate, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    org = ctx.organization
    if payload.name is not None:
        org.name = payload.name
    if payload.timezone is not None and payload.timezone != org.timezone:
        org.timezone = payload.timezone
        # Schedules are set in local time, so their next run moves with the zone.
        for schedule in db.query(ReportSchedule).filter(ReportSchedule.organization_id == org.id, ReportSchedule.enabled.is_(True)):
            schedule.next_run_at = scheduler.next_run(schedule, org.timezone)
    db.commit()
    return _settings(ctx)


@router.get("/export")
def export(ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    body = json.dumps(export_organization(db, ctx.organization), indent=2, ensure_ascii=False)
    filename = f"auto-reporter-export-{date.today().isoformat()}.json"
    return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


async def _revoke_slack_tokens(db: Session, org_id: int) -> None:
    """Best effort: tell Slack to drop our tokens before we forget them."""
    for workspace in db.query(Workspace).filter(Workspace.organization_id == org_id, Workspace.access_token.isnot(None)):
        try:
            token = EncryptionService().decrypt(workspace.access_token)
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(settings.SLACK_API_URL.rstrip("/") + "/auth.revoke", headers={"Authorization": f"Bearer {token}"})
        except Exception:
            pass


@router.post("/delete")
async def delete(payload: DeleteOrganizationRequest, response: Response, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    org = ctx.organization
    if payload.confirm_name.strip() != org.name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Type the organization's name exactly to confirm.")
    if not verify_password(payload.password, ctx.account.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Your password is incorrect")
    await _revoke_slack_tokens(db, org.id)
    delete_organization(db, org.id)
    db.commit()
    response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/")
    return {"ok": True}
