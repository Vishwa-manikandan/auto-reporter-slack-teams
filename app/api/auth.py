import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core import tenancy
from app.core.auth import AuthContext, get_auth, get_verified_auth, require_owner
from app.core.config import settings
from app.db.session import get_db
from app.models.oauth_state import OAuthState
from app.models.workspace import Workspace
from app.services.encryption_service import EncryptionService, EncryptionServiceError

logger = logging.getLogger("auto_reporter.slack_oauth")
router = APIRouter()


def _slack_api(method: str) -> str:
    return settings.SLACK_API_URL.rstrip("/") + "/" + method


def _hash_state(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


@router.get("/slack/install")
async def slack_install(ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    if not settings.SLACK_CLIENT_ID or not settings.SLACK_REDIRECT_URI:
        return _back_to_app("error", "not_configured")

    state = secrets.token_urlsafe(32)
    state_hash = _hash_state(state)
    expires_at = utcnow() + timedelta(seconds=settings.OAUTH_STATE_TTL_SECONDS)

    oauth_state = OAuthState(
        state_hash=state_hash,
        expires_at=expires_at,
        used=False,
        organization_id=ctx.organization_id,
        account_id=ctx.account.id,
    )
    db.add(oauth_state)
    db.commit()

    params = {
        "client_id": settings.SLACK_CLIENT_ID,
        "scope": settings.SLACK_SCOPES,
        "redirect_uri": settings.SLACK_REDIRECT_URI,
        "state": state,
    }
    auth_url = f"{settings.SLACK_AUTHORIZE_URL}?{urlencode(params)}"
    return RedirectResponse(url=auth_url)


class _CallbackFailed(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def _back_to_app(result: str, reason: str | None = None) -> RedirectResponse:
    """Send the browser back to the setup screen. Only fixed reason codes go in the URL."""
    query = {"slack": result}
    if reason:
        query["reason"] = reason
    return RedirectResponse(url=f"/ui/?{urlencode(query)}#/setup", status_code=status.HTTP_303_SEE_OTHER)


# The callback is a browser redirect from Slack, so it answers with redirects
# into the app rather than JSON errors. It checks the session itself.
public_router = APIRouter()


@public_router.get("/slack/callback")
async def slack_callback(
    request: Request,
    code: str = Query(None),
    state: str = Query(None),
    error: str = Query(None),
    db: Session = Depends(get_db),
):
    try:
        ctx = require_owner(get_verified_auth(get_auth(request, db)))
    except HTTPException as exc:
        return _back_to_app("error", "signed_out" if exc.status_code == 401 else "not_allowed")
    try:
        workspace = await _complete_install(db, ctx, code, state, error)
    except _CallbackFailed as failed:
        db.rollback()
        logger.warning("Slack connect failed for org %s: %s", ctx.organization_id, failed.reason)
        return _back_to_app("error", failed.reason)
    return _back_to_app("connected") if workspace else _back_to_app("error", "slack_error")


async def _complete_install(db: Session, ctx: AuthContext, code, state, error) -> Workspace:
    if error:
        raise _CallbackFailed("denied" if error == "access_denied" else "slack_error")
    if not code or not state:
        raise _CallbackFailed("bad_request")
    if not settings.SLACK_CLIENT_ID or not settings.SLACK_CLIENT_SECRET or not settings.SLACK_REDIRECT_URI:
        raise _CallbackFailed("not_configured")

    state_hash = _hash_state(state)
    now = utcnow()
    consumed = db.query(OAuthState).filter(
        OAuthState.state_hash == state_hash,
        OAuthState.used.is_(False),
        OAuthState.expires_at > now,
        OAuthState.organization_id == ctx.organization_id,
        OAuthState.account_id == ctx.account.id,
    ).update({"used": True})
    if consumed == 0:
        known = db.query(OAuthState).filter(OAuthState.state_hash == state_hash).first()
        raise _CallbackFailed("expired" if known is not None and known.expires_at <= now else "invalid_state")
    db.commit()

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                _slack_api("oauth.v2.access"),
                data={
                    "client_id": settings.SLACK_CLIENT_ID,
                    "client_secret": settings.SLACK_CLIENT_SECRET,
                    "code": code,
                    "redirect_uri": settings.SLACK_REDIRECT_URI,
                },
            )
        data = response.json() if response.status_code == 200 else None
    except Exception:
        raise _CallbackFailed("slack_unreachable")

    if not isinstance(data, dict) or not data.get("ok"):
        if isinstance(data, dict):
            logger.warning("oauth.v2.access error: %s", data.get("error"))
        raise _CallbackFailed("slack_error")

    access_token = data.get("access_token") or (data.get("bot") or {}).get("bot_access_token")
    team = data.get("team") or {}
    team_id = team.get("id") or data.get("team_id")
    team_name = team.get("name")
    if not access_token or not team_id:
        raise _CallbackFailed("slack_error")

    try:
        encrypted_token = EncryptionService().encrypt(access_token)
    except EncryptionServiceError:
        raise _CallbackFailed("not_configured")

    workspace = db.query(Workspace).filter(Workspace.slack_team_id == team_id).first()
    if workspace and workspace.organization_id not in (None, ctx.organization_id):
        raise _CallbackFailed("other_org")
    if workspace:
        workspace.organization_id = ctx.organization_id
        workspace.access_token = encrypted_token
        if team_name:
            workspace.name = team_name
    else:
        workspace = Workspace(
            organization_id=ctx.organization_id,
            slack_team_id=team_id,
            name=team_name,
            access_token=encrypted_token,
        )
        db.add(workspace)
    db.commit()
    return workspace


@router.delete("/workspaces/{workspace_id}")
@router.post("/workspaces/{workspace_id}/disconnect")
async def disconnect_workspace(workspace_id: int, ctx: AuthContext = Depends(require_owner), db: Session = Depends(get_db)):
    workspace = tenancy.get_workspace(db, ctx.organization_id, workspace_id)
    revoked = False
    if workspace.access_token:
        try:
            encryption_service = EncryptionService()
            decrypted_token = encryption_service.decrypt(workspace.access_token)
            async with httpx.AsyncClient(timeout=30.0) as client:
                try:
                    resp = await client.post(
                        _slack_api("auth.revoke"),
                        headers={"Authorization": f"Bearer {decrypted_token}"},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        if isinstance(data, dict) and data.get("ok"):
                            revoked = True
                except Exception:
                    revoked = False
        except Exception:
            revoked = False
    workspace.access_token = None
    db.commit()
    return {"message": "Workspace disconnected", "revoked": revoked}
