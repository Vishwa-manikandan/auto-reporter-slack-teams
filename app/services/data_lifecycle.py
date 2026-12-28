"""Exporting and permanently deleting an organization's data."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.account import AuthSession, Invitation, Membership, Organization
from app.models.channel import Channel
from app.models.correction import Correction
from app.models.message import Message
from app.models.oauth_state import OAuthState
from app.models.report import Report
from app.models.report_item import ReportItem
from app.models.schedule import ReportSchedule
from app.models.sync_state import SyncState
from app.models.thread import Thread
from app.models.workspace import Workspace
from app.services.report_export import serialize_item, serialize_report


def _iso(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def export_organization(db: Session, org: Organization) -> dict:
    workspaces = db.query(Workspace).filter(Workspace.organization_id == org.id).all()
    ws_ids = [w.id for w in workspaces]
    channels = db.query(Channel).filter(Channel.workspace_id.in_(ws_ids)).all() if ws_ids else []
    ch_ids = [c.id for c in channels]
    reports = db.query(Report).filter(Report.organization_id == org.id).order_by(Report.id).all()
    report_ids = [r.id for r in reports]
    items = db.query(ReportItem).filter(ReportItem.report_id.in_(report_ids)).all() if report_ids else []
    item_ids = [i.id for i in items]
    corrections = db.query(Correction).filter(Correction.report_item_id.in_(item_ids)).all() if item_ids else []
    messages = db.query(Message).filter(Message.channel_id.in_(ch_ids)).order_by(Message.id).all() if ch_ids else []
    members = db.query(Membership).filter(Membership.organization_id == org.id).all()
    schedules = db.query(ReportSchedule).filter(ReportSchedule.organization_id == org.id).all()
    by_report: dict[int, list] = {}
    for item in items:
        by_report.setdefault(item.report_id, []).append(serialize_item(item))
    return {
        "format": "auto-reporter-export/1",
        "organization": {"id": org.id, "name": org.name, "timezone": org.timezone, "created_at": _iso(org.created_at)},
        "members": [
            {"name": m.account.name, "email": m.account.email, "role": m.role, "joined_at": _iso(m.created_at)} for m in members
        ],
        # Access tokens are never exported.
        "slack_workspaces": [{"id": w.id, "slack_team_id": w.slack_team_id, "name": w.name} for w in workspaces],
        "channels": [
            {"id": c.id, "slack_channel_id": c.slack_channel_id, "name": c.name, "is_private": bool(c.is_private), "is_selected": bool(c.is_selected)}
            for c in channels
        ],
        "schedules": [
            {"channel_id": s.channel_id, "frequency": s.frequency, "weekday": s.weekday, "hour": s.hour, "minute": s.minute,
             "post_to_slack": s.post_to_slack, "email_team": s.email_team, "enabled": s.enabled}
            for s in schedules
        ],
        "reports": [{**serialize_report(r), "items": by_report.get(r.id, [])} for r in reports],
        "corrections": [
            {"report_item_id": c.report_item_id, "verdict": c.verdict, "note": c.note, "created_at": _iso(c.created_at)}
            for c in corrections
        ],
        "messages": [
            {"channel_id": m.channel_id, "ts": m.slack_message_ts, "thread_ts": m.thread_ts, "text": m.text,
             "user": (m.message_data or {}).get("user_name") or (m.message_data or {}).get("user")}
            for m in messages
        ],
    }


def delete_organization(db: Session, org_id: int) -> None:
    """Remove every row that belongs to the organization. The caller commits."""
    ws_ids = [w for (w,) in db.query(Workspace.id).filter(Workspace.organization_id == org_id).all()]
    ch_ids = [c for (c,) in db.query(Channel.id).filter(Channel.workspace_id.in_(ws_ids)).all()] if ws_ids else []
    report_ids = [r for (r,) in db.query(Report.id).filter(Report.organization_id == org_id).all()]
    item_ids = [i for (i,) in db.query(ReportItem.id).filter(ReportItem.report_id.in_(report_ids)).all()] if report_ids else []

    def wipe(model, column, ids):
        if ids:
            db.query(model).filter(column.in_(ids)).delete(synchronize_session=False)

    db.query(ReportSchedule).filter(ReportSchedule.organization_id == org_id).delete(synchronize_session=False)
    wipe(Correction, Correction.report_item_id, item_ids)
    wipe(ReportItem, ReportItem.id, item_ids)
    wipe(Report, Report.id, report_ids)
    wipe(Message, Message.channel_id, ch_ids)
    wipe(Thread, Thread.channel_id, ch_ids)
    wipe(SyncState, SyncState.channel_id, ch_ids)
    wipe(Channel, Channel.id, ch_ids)
    wipe(Workspace, Workspace.id, ws_ids)
    db.query(OAuthState).filter(OAuthState.organization_id == org_id).delete(synchronize_session=False)
    db.query(Invitation).filter(Invitation.organization_id == org_id).delete(synchronize_session=False)
    db.query(AuthSession).filter(AuthSession.organization_id == org_id).delete(synchronize_session=False)
    db.query(Membership).filter(Membership.organization_id == org_id).delete(synchronize_session=False)
    db.query(Organization).filter(Organization.id == org_id).delete(synchronize_session=False)
