"""Organization-scoped lookups.

Every customer-facing query for a workspace, channel or report must go through
these helpers so it is filtered by the caller's organization. A record that
belongs to another organization is reported as "not found", never "forbidden",
so ids from other customers cannot be probed.
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Query, Session

from app.models.channel import Channel
from app.models.report import Report
from app.models.workspace import Workspace
from app.services.encryption_service import EncryptionService, EncryptionServiceError
from app.services.slack_service import SlackAuthError, SlackService

SLACK_NOT_CONNECTED = "Connect your Slack workspace first (Settings → Connect Slack)."


def workspaces(db: Session, organization_id: int) -> Query:
    return db.query(Workspace).filter(Workspace.organization_id == organization_id)


def channels(db: Session, organization_id: int) -> Query:
    return db.query(Channel).join(Workspace, Channel.workspace_id == Workspace.id).filter(
        Workspace.organization_id == organization_id
    )


def reports(db: Session, organization_id: int) -> Query:
    return db.query(Report).filter(Report.organization_id == organization_id)


def get_workspace(db: Session, organization_id: int, workspace_id: int) -> Workspace:
    workspace = workspaces(db, organization_id).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


def get_channel(db: Session, organization_id: int, channel_id: int) -> Channel:
    channel = channels(db, organization_id).filter(Channel.id == channel_id).first()
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    return channel


def get_report(db: Session, organization_id: int, report_id: int) -> Report:
    report = reports(db, organization_id).filter(Report.id == report_id).first()
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    return report


def connected_workspace(db: Session, organization_id: int) -> Optional[Workspace]:
    return (
        workspaces(db, organization_id)
        .filter(Workspace.access_token.isnot(None))
        .order_by(Workspace.id.asc())
        .first()
    )


def slack_service_for(db: Session, organization_id: int, workspace: Optional[Workspace] = None) -> SlackService:
    """A Slack client authorised with this organization's own OAuth token.

    There is deliberately no fallback to a server-wide bot token: that would let
    one customer read or post into another customer's Slack.
    """
    workspace = workspace or connected_workspace(db, organization_id)
    if workspace is None or not workspace.access_token:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SLACK_NOT_CONNECTED)
    try:
        token = EncryptionService().decrypt(workspace.access_token)
        return SlackService(token=token)
    except (EncryptionServiceError, SlackAuthError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The saved Slack connection is no longer valid. Reconnect Slack.",
        )
