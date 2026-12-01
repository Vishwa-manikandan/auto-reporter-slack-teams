"""Slack connection, channel choice and posting, scoped to the caller's organization."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from slack_sdk.errors import SlackApiError
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.auth import AuthContext, get_auth
from app.db.session import get_db
from app.models.channel import Channel
from app.models.report_item import ReportItem
from app.models.workspace import Workspace
from app.services.report_export import render_slack
from app.services.slack_service import (
    SlackAuthError,
    SlackPermissionError,
    SlackRateLimitError,
    SlackService,
    SlackServiceError,
)

router = APIRouter()


class PostMessageRequest(BaseModel):
    text: Optional[str] = None
    report_id: Optional[int] = None
    channel_id: Optional[int] = None


class ChannelSelection(BaseModel):
    channel_ids: List[int] = Field(default_factory=list, max_length=200)


def _slack_http_error(exc: SlackServiceError) -> HTTPException:
    if isinstance(exc, SlackAuthError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Slack rejected the saved connection. Reconnect Slack.")
    if isinstance(exc, SlackPermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Slack permission missing: {exc.error or exc}")
    if isinstance(exc, SlackRateLimitError):
        return HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Slack is rate limiting requests. Try again shortly.")
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))


def _channel_json(channel: Channel) -> dict:
    return {
        "id": channel.id,
        "slack_channel_id": channel.slack_channel_id,
        "name": channel.name,
        "is_private": bool(channel.is_private),
        "is_selected": bool(channel.is_selected),
    }


@router.get("/connection")
@router.get("/status")
async def connection(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Whether this organization has connected Slack, and whether the token still works."""
    workspace = tenancy.connected_workspace(db, ctx.organization_id)
    if workspace is None:
        return {"connected": False, "workspace": None}
    service = tenancy.slack_service_for(db, ctx.organization_id, workspace)
    try:
        info = await service.get_workspace_info()
    except SlackServiceError as exc:
        raise _slack_http_error(exc)
    finally:
        await service.close()
    return {
        "connected": True,
        "workspace": {"id": workspace.id, "name": workspace.name or info.get("team"), "slack_team_id": workspace.slack_team_id},
    }


@router.get("/workspaces")
async def list_workspaces(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    rows = tenancy.workspaces(db, ctx.organization_id).order_by(Workspace.id.asc()).all()
    return {
        "workspaces": [
            {"id": w.id, "name": w.name, "slack_team_id": w.slack_team_id, "connected": bool(w.access_token)}
            for w in rows
        ]
    }


@router.get("/channels")
async def list_channels(refresh: bool = True, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Channels the connected Slack app can see, saved so they can be chosen and synced."""
    workspace = tenancy.connected_workspace(db, ctx.organization_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=tenancy.SLACK_NOT_CONNECTED)

    if refresh:
        service = tenancy.slack_service_for(db, ctx.organization_id, workspace)
        try:
            remote = await service.get_channels(include_private=True)
        except SlackServiceError as exc:
            raise _slack_http_error(exc)
        finally:
            await service.close()

        existing = {c.slack_channel_id: c for c in db.query(Channel).filter(Channel.workspace_id == workspace.id).all()}
        for item in remote:
            slack_id = item.get("id")
            if not slack_id or item.get("is_archived"):
                continue
            channel = existing.get(slack_id)
            if channel is None:
                channel = Channel(workspace_id=workspace.id, slack_channel_id=slack_id, is_selected=False)
                db.add(channel)
            channel.name = item.get("name") or slack_id
            channel.is_private = bool(item.get("is_private"))
        db.commit()

    rows = db.query(Channel).filter(Channel.workspace_id == workspace.id).order_by(Channel.name.asc()).all()
    return {"workspace_id": workspace.id, "channels": [_channel_json(c) for c in rows]}


@router.post("/channels/select")
async def select_channels(payload: ChannelSelection, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Set exactly which channels are reported on. Public channels are joined automatically."""
    wanted = set(payload.channel_ids)
    rows = tenancy.channels(db, ctx.organization_id).all()
    known = {c.id for c in rows}
    unknown = wanted - known
    if unknown:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")

    to_join = [c for c in rows if c.id in wanted and not c.is_selected and not c.is_private]
    for channel in rows:
        channel.is_selected = channel.id in wanted
    db.commit()

    join_errors = []
    if to_join:
        service = tenancy.slack_service_for(db, ctx.organization_id)
        try:
            for channel in to_join:
                try:
                    await service.client.conversations_join(channel=channel.slack_channel_id)
                except SlackApiError as exc:
                    join_errors.append({"channel": channel.name, "error": exc.response.get("error") if exc.response else str(exc)})
        finally:
            await service.close()

    return {
        "selected": [_channel_json(c) for c in rows if c.is_selected],
        "join_errors": join_errors,
        "note": "For private channels, invite the app in Slack with /invite @Auto-Reporter.",
    }


@router.post("/post")
async def post_message(payload: PostMessageRequest, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Send a report (or text) to one of this organization's Slack channels."""
    text = payload.text
    channel: Optional[Channel] = None

    if payload.report_id is not None:
        report = tenancy.get_report(db, ctx.organization_id, payload.report_id)
        if not text:
            items = (
                db.query(ReportItem)
                .filter(ReportItem.report_id == report.id)
                .order_by(ReportItem.position.asc(), ReportItem.id.asc())
                .all()
            )
            text = render_slack(report, items)
        if payload.channel_id is None and report.channel_id:
            channel = tenancy.get_channel(db, ctx.organization_id, report.channel_id)

    if payload.channel_id is not None:
        channel = tenancy.get_channel(db, ctx.organization_id, payload.channel_id)

    if not text or not text.strip():
        raise HTTPException(status_code=400, detail="Provide text or a report_id to send")
    if channel is None:
        raise HTTPException(status_code=400, detail="Choose a channel to send to")

    workspace = tenancy.get_workspace(db, ctx.organization_id, channel.workspace_id)
    service: SlackService = tenancy.slack_service_for(db, ctx.organization_id, workspace)
    try:
        result = await service.client.chat_postMessage(channel=channel.slack_channel_id, text=text)
    except SlackApiError as exc:
        error = exc.response.get("error") if exc.response else str(exc)
        raise HTTPException(status_code=502, detail=f"Slack rejected the message: {error}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Slack request failed: {exc}")
    finally:
        await service.close()

    return {"ok": True, "channel": channel.name, "ts": result.get("ts")}
