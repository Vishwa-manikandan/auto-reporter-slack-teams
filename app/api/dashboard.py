"""The home screen: what needs attention, from this organization's real reports and Slack data."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.auth import AuthContext, get_verified_auth
from app.core.clock import utcnow
from app.db.session import get_db
from app.models.channel import Channel
from app.models.message import Message
from app.models.report import Report
from app.models.report_item import ReportItem
from app.models.schedule import ReportSchedule
from app.services import scheduler
from app.services.report_export import CATEGORY_ORDER

router = APIRouter()

# Reports older than this don't feed the home screen's open items.
CURRENT_WINDOW_DAYS = 30
ACTIVITY_DAYS = 7


def _iso(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def _current_reports(db: Session, org_id: int) -> list[Report]:
    """The newest report for each channel, plus pasted reports, from the last 30 days.

    A daily and a weekly report on one channel cover the same messages, so
    counting both would show every item twice.
    """
    since = utcnow() - timedelta(days=CURRENT_WINDOW_DAYS)
    rows = (
        tenancy.reports(db, org_id)
        .filter(Report.generated_at >= since)
        .order_by(Report.generated_at.desc(), Report.id.desc())
        .all()
    )
    seen: set[int] = set()
    current = []
    for report in rows:
        if report.channel_id is not None:
            if report.channel_id in seen:
                continue
            seen.add(report.channel_id)
        current.append(report)
    return current


def _quote(item: ReportItem) -> str | None:
    refs = item.source_references or []
    if refs and isinstance(refs[0], dict):
        quote = refs[0].get("quote")
        speaker = refs[0].get("speaker")
        if quote:
            return f"{speaker}: {quote}" if speaker else quote
    return None


def _item(item: ReportItem, report: Report) -> dict:
    return {
        "id": item.id,
        "report_id": report.id,
        "report_title": report.title,
        "category": item.category,
        "text": item.description or item.title or "",
        "assignee": item.assignee,
        "done": bool(item.done),
        "flagged": item.status == "flagged",
        "quote": _quote(item),
        "created_at": _iso(item.created_at),
    }


def _message_day(message: Message) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(message.slack_message_ts), tz=timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


@router.get("")
def dashboard(ctx: AuthContext = Depends(get_verified_auth), db: Session = Depends(get_db)):
    org = ctx.organization_id
    now = utcnow()
    workspace = tenancy.connected_workspace(db, org)
    selected = tenancy.channels(db, org).filter(Channel.is_selected.is_(True)).order_by(Channel.name.asc()).all()

    current = _current_reports(db, org)
    by_id = {r.id: r for r in current}
    items = []
    if by_id:
        items = (
            db.query(ReportItem)
            .filter(ReportItem.report_id.in_(list(by_id)))
            .order_by(ReportItem.report_id.desc(), ReportItem.position.asc(), ReportItem.id.asc())
            .all()
        )
    live = [i for i in items if i.status != "flagged"]
    open_items = [i for i in live if not i.done]
    blockers = [i for i in open_items if i.category == "blocker"]
    actions = [i for i in live if i.category == "action_item"]
    day_ago = now - timedelta(days=1)

    # Slack activity per day, for the channels this organization reports on.
    start = (now - timedelta(days=ACTIVITY_DAYS - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    days = [(start + timedelta(days=n)).date() for n in range(ACTIVITY_DAYS)]
    per_day: Counter = Counter()
    per_channel: Counter = Counter()
    last_message: dict[int, datetime] = {}
    if selected:
        ids = [c.id for c in selected]
        # slack_message_ts is "seconds.micro" text; compare as numbers in Python.
        recent = db.query(Message).filter(Message.channel_id.in_(ids)).all()
        for message in recent:
            when = _message_day(message)
            if when is None:
                continue
            if when >= start:
                per_day[when.date()] += 1
                per_channel[message.channel_id] += 1
            if message.channel_id not in last_message or when > last_message[message.channel_id]:
                last_message[message.channel_id] = when
    reports_per_day = Counter(
        r.generated_at.date() for r in tenancy.reports(db, org).filter(Report.generated_at >= start).all() if r.generated_at
    )

    channel_cards = []
    for channel in selected:
        latest = next((r for r in current if r.channel_id == channel.id), None)
        open_count = sum(1 for i in open_items if latest and i.report_id == latest.id)
        channel_cards.append({
            "id": channel.id,
            "name": channel.name,
            "is_private": bool(channel.is_private),
            "messages_7d": per_channel.get(channel.id, 0),
            "last_message_at": _iso(last_message.get(channel.id)),
            "latest_report": {"id": latest.id, "generated_at": _iso(latest.generated_at), "report_type": latest.report_type} if latest else None,
            "open_items": open_count,
        })

    latest_report = current[0] if current else None
    latest_counts = Counter(i.category for i in live if latest_report and i.report_id == latest_report.id)

    total_messages = 0
    if selected:
        total_messages = db.query(func.count(Message.id)).filter(Message.channel_id.in_([c.id for c in selected])).scalar() or 0

    upcoming = (
        db.query(ReportSchedule)
        .filter(ReportSchedule.organization_id == org, ReportSchedule.enabled.is_(True), ReportSchedule.next_run_at.isnot(None))
        .order_by(ReportSchedule.next_run_at)
        .first()
    )
    upcoming_channel = db.get(Channel, upcoming.channel_id) if upcoming else None

    return {
        "next_schedule": {
            "channel_name": upcoming_channel.name,
            "description": scheduler.describe(upcoming),
            "next_run_at": _iso(upcoming.next_run_at),
        } if upcoming and upcoming_channel else None,
        "setup": {
            "slack_connected": workspace is not None,
            "workspace_name": workspace.name if workspace else None,
            "channels_selected": len(selected),
            "messages_synced": total_messages,
            "reports": tenancy.reports(db, org).count(),
        },
        "latest_report": {
            "id": latest_report.id,
            "title": latest_report.title,
            "summary": latest_report.executive_summary,
            "report_type": latest_report.report_type,
            "channel_id": latest_report.channel_id,
            "generated_at": _iso(latest_report.generated_at),
            "counts": {c: latest_counts.get(c, 0) for c in CATEGORY_ORDER},
        } if latest_report else None,
        "stats": {
            "open_blockers": len(blockers),
            "new_blockers_24h": sum(1 for i in blockers if i.created_at and i.created_at >= day_ago),
            "open_action_items": sum(1 for i in actions if not i.done),
            "done_action_items": sum(1 for i in actions if i.done),
            "open_items": len(open_items),
        },
        "attention": [_item(i, by_id[i.report_id]) for i in blockers[:5]],
        "priorities": [_item(i, by_id[i.report_id]) for i in actions[:8]],
        "activity": {
            "days": [
                {"date": d.isoformat(), "messages": per_day.get(d, 0), "reports": reports_per_day.get(d, 0)}
                for d in days
            ],
            "messages_7d": sum(per_day.values()),
        },
        "channels": channel_cards,
    }
