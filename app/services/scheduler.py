"""Runs report schedules: sync the channel, build the report, share it.

A single background task in each app process checks for due schedules every
minute. A schedule is claimed by moving its ``next_run_at`` forward in one
conditional UPDATE, so several processes or replicas never run the same
schedule twice.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from slack_sdk.errors import SlackApiError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import settings
from app.models.account import Account, Membership, Organization
from app.models.channel import Channel
from app.models.report import Report
from app.models.report_item import ReportItem
from app.models.schedule import ReportSchedule
from app.models.workspace import Workspace
from app.services import email_service
from app.services.report_export import render_email, render_slack
from app.services.slack_service import error_code

logger = logging.getLogger("auto_reporter.scheduler")


def zone(name: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo("UTC")


def next_run(schedule: ReportSchedule, tz_name: str, after: Optional[datetime] = None) -> datetime:
    """The next local run time strictly after ``after`` (naive UTC), returned as naive UTC."""
    tz = zone(tz_name)
    after = after or utcnow()
    local_after = after.replace(tzinfo=timezone.utc).astimezone(tz)
    candidate = local_after.replace(hour=schedule.hour, minute=schedule.minute, second=0, microsecond=0)
    for _ in range(8):
        if candidate > local_after and (schedule.frequency != "weekly" or candidate.weekday() == schedule.weekday):
            break
        # Step by calendar day in local time, so the hour stays put across DST changes.
        naive = candidate.replace(tzinfo=None) + timedelta(days=1)
        candidate = naive.replace(tzinfo=tz)
    return candidate.astimezone(timezone.utc).replace(tzinfo=None)


def describe(schedule: ReportSchedule) -> str:
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    at = f"{schedule.hour:02d}:{schedule.minute:02d}"
    return f"Every {days[schedule.weekday]} at {at}" if schedule.frequency == "weekly" else f"Every day at {at}"


async def _post_to_slack(db: Session, organization_id: int, report: Report, channel: Channel) -> None:
    from app.core import tenancy

    workspace = db.get(Workspace, channel.workspace_id)
    service = tenancy.slack_service_for(db, organization_id, workspace)
    items = db.query(ReportItem).filter(ReportItem.report_id == report.id).order_by(ReportItem.position, ReportItem.id).all()
    try:
        await service.client.chat_postMessage(channel=channel.slack_channel_id, text=render_slack(report, items))
    finally:
        await service.close()


def _email_team(db: Session, organization_id: int, report: Report) -> int:
    items = db.query(ReportItem).filter(ReportItem.report_id == report.id).order_by(ReportItem.position, ReportItem.id).all()
    body = render_email(report, items).split("\n", 2)[2]  # drop the "Subject:" line
    body += f"\n\nOpen it in Auto-Reporter: {email_service.link('/reports/' + str(report.id))}\n"
    recipients = (
        db.query(Account)
        .join(Membership, Membership.account_id == Account.id)
        .filter(Membership.organization_id == organization_id, Account.is_active.is_(True), Account.email_verified_at.isnot(None))
        .all()
    )
    sent = 0
    for account in recipients:
        try:
            email_service.send(email_service.Email(to=account.email, subject=report.title or "Status report", text=body))
            sent += 1
        except email_service.EmailError:
            logger.warning("Scheduled report email to %s failed", account.email)
    return sent


async def run_schedule(db: Session, schedule: ReportSchedule) -> dict:
    """Run one schedule now and record the outcome on it."""
    from app.api.reports import _generate
    from app.services.sync_service import SyncService

    org = db.get(Organization, schedule.organization_id)
    channel = db.get(Channel, schedule.channel_id)
    result = {"status": "ok", "report_id": None, "error": None, "posted": False, "emailed": 0}
    try:
        if channel is None or not channel.is_selected:
            raise RuntimeError("The channel is no longer chosen for reports.")
        sync = await SyncService(db).incremental_sync(channel.id)
        if sync.get("status") != "completed":
            raise RuntimeError(f"Couldn't sync #{channel.name}: {sync.get('error') or 'unknown error'}")
        try:
            generated = await _generate(db, schedule.organization_id, schedule.frequency, channel.id, True)
        except HTTPException as exc:
            if exc.status_code == 409 and "No messages" in str(exc.detail):
                result["status"] = "skipped"
                result["error"] = f"No new messages in #{channel.name}, so there was nothing to report."
                return result
            raise RuntimeError(str(exc.detail))
        report = db.get(Report, generated["report_id"])
        result["report_id"] = report.id
        if schedule.post_to_slack:
            try:
                await _post_to_slack(db, schedule.organization_id, report, channel)
                result["posted"] = True
            except HTTPException as exc:
                raise RuntimeError(f"Report created, but posting to Slack failed: {exc.detail}")
            except SlackApiError as exc:
                error = error_code(exc)
                raise RuntimeError(f"Report created, but Slack refused the post: {error}")
        if schedule.email_team:
            result["emailed"] = _email_team(db, schedule.organization_id, report)
    except Exception as exc:
        db.rollback()
        result["status"] = "failed"
        result["error"] = str(exc)[:500]
        logger.warning("Schedule %s failed: %s", schedule.id, exc)
    finally:
        schedule = db.get(ReportSchedule, schedule.id)
        if schedule is not None:
            schedule.last_run_at = utcnow()
            schedule.last_status = result["status"]
            schedule.last_error = result["error"]
            if result["report_id"]:
                schedule.last_report_id = result["report_id"]
            if org is not None and schedule.next_run_at is None and schedule.enabled:
                schedule.next_run_at = next_run(schedule, org.timezone)
            db.commit()
    return result


def claim_due(db: Session, now: Optional[datetime] = None) -> list[int]:
    """Claim schedules that are due, moving each one's next run forward first."""
    now = now or utcnow()
    due = (
        db.query(ReportSchedule)
        .filter(ReportSchedule.enabled.is_(True), ReportSchedule.next_run_at.isnot(None), ReportSchedule.next_run_at <= now)
        .order_by(ReportSchedule.next_run_at)
        .limit(50)
        .all()
    )
    claimed = []
    for schedule in due:
        org = db.get(Organization, schedule.organization_id)
        following = next_run(schedule, org.timezone if org else "UTC", after=now)
        updated = (
            db.query(ReportSchedule)
            .filter(ReportSchedule.id == schedule.id, ReportSchedule.next_run_at == schedule.next_run_at)
            .update({ReportSchedule.next_run_at: following}, synchronize_session=False)
        )
        db.commit()
        if updated:
            claimed.append(schedule.id)
    return claimed


async def tick(session_factory: Callable[[], Session]) -> int:
    db = session_factory()
    try:
        ids = claim_due(db)
        for schedule_id in ids:
            schedule = db.get(ReportSchedule, schedule_id)
            if schedule is not None:
                await run_schedule(db, schedule)
        return len(ids)
    finally:
        db.close()


async def run_forever(session_factory: Callable[[], Session]) -> None:
    logger.info("Report scheduler started (every %ss)", settings.SCHEDULER_INTERVAL_SECONDS)
    while True:
        try:
            await tick(session_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduler tick failed")
        await asyncio.sleep(settings.SCHEDULER_INTERVAL_SECONDS)
