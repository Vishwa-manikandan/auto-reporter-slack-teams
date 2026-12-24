"""Pull messages from the organization's selected Slack channels."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.auth import AuthContext, get_auth
from app.db.session import get_db
from app.models.channel import Channel
from app.models.message import Message
from app.models.sync_state import SyncState
from app.services.sync_service import SyncService

router = APIRouter()


@router.post("/start")
async def start_sync(channel_id: int = None, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Sync one channel, or every selected channel when no channel is given."""
    service = SyncService(db)
    if channel_id is not None:
        channel = tenancy.get_channel(db, ctx.organization_id, channel_id)
        targets = [channel]
    else:
        targets = tenancy.channels(db, ctx.organization_id).filter(Channel.is_selected.is_(True)).all()
    results = []
    for channel in targets:
        result = await service.incremental_sync(channel.id)
        results.append({"channel_id": channel.id, "channel_name": channel.name, **result})
    return {"results": results}


@router.get("/status")
async def sync_status(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    statuses = []
    for channel in tenancy.channels(db, ctx.organization_id).filter(Channel.is_selected.is_(True)).all():
        state = db.query(SyncState).filter(SyncState.channel_id == channel.id).first()
        count = db.query(Message).filter(Message.channel_id == channel.id).count()
        statuses.append(
            {
                "channel_id": channel.id,
                "channel_name": channel.name,
                "message_count": count,
                "last_sync": state.synced_at.isoformat() if state and state.synced_at else None,
            }
        )
    return {"channels": statuses}


@router.get("/messages")
async def get_messages(channel_id: int, limit: int = 100, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    channel = tenancy.get_channel(db, ctx.organization_id, channel_id)
    limit = max(1, min(limit, 500))
    rows = db.query(Message).filter(Message.channel_id == channel.id).order_by(Message.id.desc()).limit(limit).all()
    return {
        "messages": [
            {"id": m.id, "slack_message_ts": m.slack_message_ts, "text": m.text, "thread_ts": m.thread_ts}
            for m in reversed(rows)
        ],
        "count": len(rows),
    }
