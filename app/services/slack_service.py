from typing import List, Dict, Any, Optional

from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient

from app.core.config import settings


class SlackServiceError(Exception):
    """Base exception for Slack service errors."""

    def __init__(self, message: str, error: Optional[str] = None, response: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.error = error
        self.response = response or {}


class SlackAuthError(SlackServiceError):
    pass


class SlackPermissionError(SlackServiceError):
    pass


class SlackRateLimitError(SlackServiceError):
    pass


# Slack error codes, in words a customer can act on.
FRIENDLY_ERRORS = {
    "not_in_channel": "The Auto-Reporter app isn't in this channel. In Slack, type /invite @Auto-Reporter in the channel.",
    "channel_not_found": "Slack can't find this channel. It may have been deleted or made private.",
    "is_archived": "This channel is archived in Slack.",
    "missing_scope": "The Slack app is missing a permission. Disconnect and connect Slack again to grant it.",
    "token_revoked": "Slack access was removed. Connect Slack again.",
    "account_inactive": "Slack access was removed. Connect Slack again.",
}


def error_code(e: "SlackApiError") -> str:
    """Slack's error code, or a short description when Slack (or a proxy) didn't send JSON."""
    try:
        return e.response.get("error") or str(e)
    except Exception:
        status = getattr(e.response, "status_code", None)
        return f"unexpected response from Slack (HTTP {status})" if status else str(e)


def _translate(e: "SlackApiError") -> "SlackServiceError":
    error = error_code(e)
    message = FRIENDLY_ERRORS.get(error)
    if error in ("invalid_auth", "not_authed", "token_revoked", "account_inactive"):
        return SlackAuthError(message or "Invalid Slack authentication", error=error, response=e.response)
    if error in ("missing_scope", "not_in_channel"):
        return SlackPermissionError(message, error=error, response=e.response)
    if error == "ratelimited":
        return SlackRateLimitError("Slack API rate limited", error=error, response=e.response)
    return SlackServiceError(message or f"Slack API error: {error}", error=error, response=e.response)


class SlackService:
    def __init__(self, token: Optional[str] = None):
        # Tokens come from each organization's own OAuth install; there is no server-wide fallback.
        self.token = token
        if not self.token:
            raise SlackAuthError("No Slack token for this workspace")
        self.client = AsyncWebClient(
            token=self.token, timeout=settings.SLACK_API_TIMEOUT, base_url=settings.SLACK_API_URL.rstrip("/") + "/"
        )

    async def test_auth(self) -> Dict[str, Any]:
        try:
            result = await self.client.auth_test()
            return {
                "ok": result.get("ok", False),
                "team": result.get("team"),
                "team_id": result.get("team_id"),
                "user": result.get("user"),
                "user_id": result.get("user_id"),
                "bot_id": result.get("bot_id"),
                "url": result.get("url"),
            }
        except SlackApiError as e:
            raise _translate(e)
        except Exception as e:
            if isinstance(e, TimeoutError) or "timeout" in str(e).lower():
                raise SlackServiceError(f"Slack API request timed out: {str(e)}")
            raise SlackServiceError(f"Slack API request failed: {str(e)}")

    async def get_workspace_info(self) -> Dict[str, Any]:
        auth_info = await self.test_auth()
        return {
            "team_id": auth_info.get("team_id"),
            "team": auth_info.get("team"),
            "url": auth_info.get("url"),
            "bot_id": auth_info.get("bot_id"),
            "user_id": auth_info.get("user_id"),
            "connected": True,
        }

    async def get_channels(self, include_private: bool = True, limit: int = 1000) -> List[Dict[str, Any]]:
        channels: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        types = "public_channel,private_channel" if include_private else "public_channel"

        while True:
            try:
                kwargs: Dict[str, Any] = {
                    "types": types,
                    "limit": min(limit, 1000),
                }
                if cursor:
                    kwargs["cursor"] = cursor
                result = await self.client.conversations_list(**kwargs)
                page_channels = result.get("channels", []) or []
                channels.extend(page_channels)
                response_metadata = result.get("response_metadata") or {}
                next_cursor = response_metadata.get("next_cursor")
                if not next_cursor:
                    break
                cursor = next_cursor
            except SlackApiError as e:
                raise _translate(e)
            except Exception as e:
                if isinstance(e, TimeoutError) or "timeout" in str(e).lower():
                    raise SlackServiceError(f"Slack API request timed out: {str(e)}")
                raise SlackServiceError(f"Slack API request failed: {str(e)}")

        return channels

    async def get_channel_history(
        self, channel_id: str, oldest: str = None, page_size: int = 200, max_messages: int = 5000
    ) -> List[Dict[str, Any]]:
        """Messages newer than ``oldest``, newest first, following Slack's pages."""
        messages: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        while len(messages) < max_messages:
            kwargs: Dict[str, Any] = {"channel": channel_id, "limit": page_size}
            if oldest:
                kwargs["oldest"] = oldest
            if cursor:
                kwargs["cursor"] = cursor
            try:
                result = await self.client.conversations_history(**kwargs)
            except SlackApiError as e:
                raise _translate(e)
            except Exception as e:
                if isinstance(e, TimeoutError) or "timeout" in str(e).lower():
                    raise SlackServiceError(f"Slack API request timed out: {str(e)}")
                raise SlackServiceError(f"Slack API request failed: {str(e)}")
            messages.extend(result.get("messages", []) or [])
            cursor = (result.get("response_metadata") or {}).get("next_cursor")
            if not result.get("has_more") or not cursor:
                break
        return messages[:max_messages]

    async def get_thread_replies(self, channel_id: str, thread_ts: str) -> List[Dict[str, Any]]:
        try:
            result = await self.client.conversations_replies(
                channel=channel_id,
                ts=thread_ts,
            )
            return result.get("messages", []) or []
        except SlackApiError as e:
            raise _translate(e)
        except Exception as e:
            if isinstance(e, TimeoutError) or "timeout" in str(e).lower():
                raise SlackServiceError(f"Slack API request timed out: {str(e)}")
            raise SlackServiceError(f"Slack API request failed: {str(e)}")

    async def reconstruct_threads(self, messages: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        threads: Dict[str, List[Dict[str, Any]]] = {}
        for msg in messages:
            thread_ts = msg.get("thread_ts")
            if thread_ts:
                if thread_ts not in threads:
                    threads[thread_ts] = []
                threads[thread_ts].append(msg)
        return threads

    async def close(self):
        try:
            if hasattr(self.client, "session") and self.client.session:
                await self.client.session.close()
        except Exception:
            pass



class SlackServiceFactory:
    @staticmethod
    def from_workspace(workspace, encryption_service=None):
        from app.services.encryption_service import EncryptionService
        if not workspace or not workspace.access_token:
            raise SlackAuthError("Workspace has no access token")
        try:
            enc = encryption_service or EncryptionService()
            decrypted = enc.decrypt(workspace.access_token)
        except Exception as e:
            raise SlackAuthError(f"Failed to decrypt workspace token: {str(e)}")
        return SlackService(token=decrypted)


    async def verify_webhook_signature(self, timestamp: str, signature: str, body: bytes, signing_secret: str) -> bool:
        import hmac
        import hashlib
        import time
        try:
            if abs(time.time() - int(timestamp)) > 300:
                return False
            sig_basestring = f"v0:{timestamp}:{body.decode('utf-8')}"
            my_signature = 'v0=' + hmac.new(signing_secret.encode(), sig_basestring.encode(), hashlib.sha256).hexdigest()
            return hmac.compare_digest(my_signature, signature)
        except Exception:
            return False
