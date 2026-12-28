"""Automatic reports per channel. Everyone can see them; owners change them."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.auth import AuthContext, get_verified_auth, require_owner
from app.db.session import get_db
from app.models.channel import Channel
from app.models.schedule import ReportSchedule
from app.services import scheduler

router = APIRouter()


class ScheduleRequest(BaseModel):
    frequency: Literal["daily", "weekly"] = "daily"
    weekday: int = Field(default=0, ge=0, le=6)
    hour: int = Field(default=9, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    post_to_slack: bool = True
    email_team: bool = False
    enabled: bool = True


def _iso(value):
    return value.isoformat() + "Z" if value else None


def _json(schedule: ReportSchedule | None, channel: Channel) -> dict:
    base = {"channel_id": channel.id, "channel_name": channel.name, "is_private": bool(channel.is_private)}
    if schedule is None:
        return {**base, "schedule": None}
    return {
        **base,
        "schedule": {
            "id": schedule.id,
            "frequency": schedule.frequency,
            "weekday": schedule.weekday,
            "hour": schedule.hour,
            "minute": schedule.minute,
            "post_to_slack": schedule.post_to_slack,
            "email_team": schedule.email_team,
            "enabled": schedule.enabled,
            "description": scheduler.describe(schedule),
            "next_run_at": _iso(schedule.next_run_at) if schedule.enabled else None,
            "last_run_at": _iso(schedule.last_run_at),
            "last_status": schedule.last_status,
            "last_error": schedule.last_error,
            "last_report_id": schedule.last_report_id,
        },
    }


def _schedule_for(db: Session, org_id: int, channel_id: int) -> ReportSchedule | None:
    return (
        db.query(ReportSchedule)
        .filter(ReportSchedule.organization_id == org_id, ReportSchedule.channel_id == channel_id)
        .first()
    )


@router.get("")
def list_schedules(ctx: AuthContext = Depends(get_verified_auth), db: Session = Depends(get_db)):
    channels = tenancy.channels(db, ctx.organization_id).filter(Channel.is_selected.is_(True)).order_by(Channel.name).all()
    rows = {s.channel_id: s for s in db.query(ReportSchedule).filter(ReportSchedule.organization_id == ctx.organization_id).all()}
    return {
        "timezone": ctx.organization.timezone,
        "can_manage": ctx.is_owner,
        "channels": [_json(rows.get(c.id), c) for c in channels],
    }


@router.put("/{channel_id}")
def save_schedule(channel_id: int, payload: ScheduleRequest, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    channel = tenancy.get_channel(db, ctx.organization_id, channel_id)
    if not channel.is_selected:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Choose #{channel.name} for reports in Slack setup first.")
    schedule = _schedule_for(db, ctx.organization_id, channel.id)
    if schedule is None:
        schedule = ReportSchedule(organization_id=ctx.organization_id, channel_id=channel.id, created_by_id=ctx.account.id)
        db.add(schedule)
    for field, value in payload.model_dump().items():
        setattr(schedule, field, value)
    schedule.next_run_at = scheduler.next_run(schedule, ctx.organization.timezone) if payload.enabled else None
    db.commit()
    return _json(schedule, channel)


@router.delete("/{channel_id}")
def delete_schedule(channel_id: int, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    channel = tenancy.get_channel(db, ctx.organization_id, channel_id)
    schedule = _schedule_for(db, ctx.organization_id, channel.id)
    if schedule is not None:
        db.delete(schedule)
        db.commit()
    return _json(None, channel)


@router.post("/{channel_id}/run")
async def run_now(channel_id: int, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    """Run a schedule right away, as a test; its regular timing doesn't change."""
    channel = tenancy.get_channel(db, ctx.organization_id, channel_id)
    schedule = _schedule_for(db, ctx.organization_id, channel.id)
    if schedule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Save a schedule for this channel first.")
    result = await scheduler.run_schedule(db, schedule)
    db.refresh(schedule)
    return {"result": result, **_json(schedule, channel)}
