import asyncio
from datetime import timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import settings
from app.models.channel import Channel
from app.models.message import Message
from app.models.sync_state import SyncState
from app.models.workspace import Workspace
from app.services.slack_service import (
    SlackAuthError,
    SlackPermissionError,
    SlackRateLimitError,
    SlackService,
    SlackServiceError,
    SlackServiceFactory,
)


class SyncService:
    def __init__(self, db: Session):
        self.db = db

    async def incremental_sync(self, channel_id: int, last_sync_ts: str = None) -> Dict[str, Any]:
        channel = self.db.query(Channel).filter(Channel.id == channel_id).first()
        if not channel:
            return {"synced_count": 0, "new_messages": 0, "status": "failed", "error": "Channel not found"}

        workspace = self.db.query(Workspace).filter(Workspace.id == channel.workspace_id).first()
        if not workspace or not workspace.access_token:
            return {"synced_count": 0, "new_messages": 0, "status": "failed", "error": "Workspace not connected"}

        try:
            service = SlackServiceFactory.from_workspace(workspace)
        except Exception as e:
            return {"synced_count": 0, "new_messages": 0, "status": "failed", "error": str(e)}

        sync_state = self.db.query(SyncState).filter(SyncState.channel_id == channel_id).first()
        oldest = last_sync_ts or (sync_state.last_sync_ts if sync_state else None)
        if not oldest:
            # First sync: bring in recent history only, not the channel's whole past.
            oldest = f"{(utcnow() - timedelta(days=settings.FIRST_SYNC_DAYS)).replace(tzinfo=timezone.utc).timestamp():.6f}"

        try:
            messages = await self._fetch_channel_messages_with_retries(service, channel.slack_channel_id, oldest)
        except Exception as e:
            try:
                await service.close()
            except Exception:
                pass
            return {"synced_count": 0, "new_messages": 0, "status": "failed", "error": str(e)}

        await self._annotate_user_names(service, messages)

        try:
            new_count, updated_count = await self.store_messages(channel_id, messages)
        except Exception as e:
            self.db.rollback()
            return {"synced_count": 0, "new_messages": 0, "status": "failed", "error": str(e)}

        try:
            if not sync_state:
                sync_state = SyncState(channel_id=channel_id)
                self.db.add(sync_state)
            if messages:
                # Checkpoint at the newest message seen, so the next sync only asks for newer ones.
                newest = max(messages, key=lambda m: float(m.get("ts") or 0)).get("ts")
                if newest and (not sync_state.last_sync_ts or float(newest) > float(sync_state.last_sync_ts)):
                    sync_state.last_sync_ts = newest
            sync_state.synced_at = utcnow()
            self.db.commit()
        except Exception:
            self.db.rollback()

        try:
            await service.close()
        except Exception:
            pass

        return {
            "synced_count": len(messages),
            "new_messages": new_count,
            "updated_messages": updated_count,
            "status": "completed",
        }

    async def _fetch_channel_messages_with_retries(self, service: SlackService, channel_id: str, oldest: str = None, max_retries: int = 3):
        attempt = 0
        while True:
            try:
                messages = await service.get_channel_history(channel_id, oldest=oldest)
                break
            except SlackRateLimitError:
                attempt += 1
                if attempt >= max_retries:
                    raise
                await asyncio.sleep(2 ** attempt)
            except (SlackAuthError, SlackPermissionError):
                raise  # retrying won't help; the message says what to do
            except SlackServiceError as exc:
                attempt += 1
                if attempt >= max_retries or getattr(exc, "error", None):
                    raise
                await asyncio.sleep(1)
        # Thread replies count too; Slack only returns their parents in the channel history.
        all_messages = []
        for msg in messages:
            all_messages.append(msg)
            if msg.get("reply_count", 0) > 0:
                thread_ts = msg.get("thread_ts") or msg.get("ts")
                try:
                    replies = await service.get_thread_replies(channel_id, thread_ts)
                    all_messages.extend(r for r in replies if r.get("ts") != thread_ts)
                except Exception:
                    pass
        return all_messages

    async def _annotate_user_names(self, service: SlackService, messages: List[Dict[str, Any]]) -> None:
        """Add a readable "user_name" to each message, so reports name people, not ids."""
        names: Dict[str, str] = {}
        for msg in messages:
            uid = msg.get("user")
            if not uid or uid in names:
                continue
            try:
                info = await service.client.users_info(user=uid)
                user = info.get("user") or {}
                profile = user.get("profile") or {}
                names[uid] = profile.get("display_name") or user.get("name") or profile.get("real_name") or uid
            except Exception:
                names[uid] = uid  # keep syncing; the id is still a valid reference
        for msg in messages:
            uid = msg.get("user")
            if uid:
                msg["user_name"] = names.get(uid, uid)

    async def deduplicate_messages(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        seen = set()
        unique = []
        for msg in messages:
            ts = msg.get("ts")
            if ts and ts not in seen:
                seen.add(ts)
                unique.append(msg)
        return unique

    async def store_messages(self, channel_id: int, messages: List[Dict[str, Any]]):
        messages = await self.deduplicate_messages(messages)
        new_count = 0
        updated_count = 0
        for msg in messages:
            ts = msg.get("ts")
            if not ts:
                continue
            existing = self.db.query(Message).filter(
                Message.channel_id == channel_id,
                Message.slack_message_ts == ts,
            ).first()
            if existing:
                # Update if changed
                existing.text = msg.get("text") or existing.text
                existing.message_data = msg
                existing.thread_ts = msg.get("thread_ts") or existing.thread_ts
                updated_count += 1
            else:
                message = Message(
                    channel_id=channel_id,
                    slack_message_ts=ts,
                    text=msg.get("text"),
                    thread_ts=msg.get("thread_ts"),
                    message_data=msg,
                )
                self.db.add(message)
                new_count += 1
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return new_count, updated_count
