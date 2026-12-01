"""Generate a report from messages the customer pastes in (no Slack sync needed)."""
from __future__ import annotations

from datetime import timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import AuthContext, get_auth
from app.core.clock import utcnow
from app.db.session import get_db
from app.models.report_item import ReportItem
from app.services.extraction import extract_items, save_report
from app.services.report_export import serialize_item, serialize_report

router = APIRouter()


class PastedMessage(BaseModel):
    user: Optional[str] = Field(default=None, max_length=120)
    text: str = Field(min_length=1, max_length=8000)
    ts: Optional[str] = Field(default=None, max_length=40)


class PasteReportRequest(BaseModel):
    messages: List[PastedMessage] = Field(min_length=1, max_length=500)
    report_type: str = "daily"
    title: Optional[str] = Field(default=None, max_length=200)


@router.post("")
async def generate_report_from_text(
    payload: PasteReportRequest, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
):
    if payload.report_type not in ("daily", "weekly"):
        raise HTTPException(status_code=400, detail="report_type must be 'daily' or 'weekly'")

    messages = [message.model_dump() for message in payload.messages]
    extraction = await extract_items(messages)
    end_time = utcnow()
    report = save_report(
        db,
        organization_id=ctx.organization_id,
        messages=messages,
        extraction=extraction,
        report_type=payload.report_type,
        title=payload.title or f"{payload.report_type.capitalize()} report",
        period_start=end_time - timedelta(days=1 if payload.report_type == "daily" else 7),
        period_end=end_time,
    )
    stored = (
        db.query(ReportItem)
        .filter(ReportItem.report_id == report.id)
        .order_by(ReportItem.position.asc(), ReportItem.id.asc())
        .all()
    )
    return {
        "report_id": report.id,
        "report": serialize_report(report),
        "items": [serialize_item(item) for item in stored],
        "mode": extraction["mode"],
        "provider": extraction["status"],
        "message_count": len(messages),
        "warning": extraction["warning"],
    }
