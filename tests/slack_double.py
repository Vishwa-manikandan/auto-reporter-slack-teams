"""A small stand-in for Slack's Web API, used by tests and local end-to-end runs.

It speaks the same HTTP protocol the real Slack does for the methods the app
calls, so the app's real Slack client, OAuth flow, sync and posting all run
unchanged against it. Point the app at it with:

    SLACK_API_URL=http://127.0.0.1:<port>/api/
    SLACK_AUTHORIZE_URL=http://127.0.0.1:<port>/oauth/v2/authorize

Run it on its own: python -m tests.slack_double --port 8899
"""
from __future__ import annotations

import argparse
import secrets
import threading
import time
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse


class SlackState:
    def __init__(self, team_id: str = "TDOUBLE", team_name: str = "Double Inc"):
        self.team_id = team_id
        self.team_name = team_name
        self.codes: set[str] = set()
        self.tokens: set[str] = set()
        self.revoked: set[str] = set()
        now = time.time()
        self.users = {"U1": "priya", "U2": "marco", "U3": "sam"}
        self.channels = {
            "C1": {"id": "C1", "name": "eng-platform", "is_private": False, "members": set()},
            "C2": {"id": "C2", "name": "launch", "is_private": False, "members": set()},
            "G1": {"id": "G1", "name": "leadership", "is_private": True, "members": set()},
        }
        self.history = {
            "C1": [
                {"ts": f"{now - 3 * 3600:.6f}", "user": "U1", "text": "We're blocked on the staging TLS cert, can't deploy until infra renews it."},
                {"ts": f"{now - 2 * 3600:.6f}", "user": "U2", "text": "I'll write the idempotency fix for the webhook retries by Thursday.", "reply_count": 1},
                {"ts": f"{now - 3600:.6f}", "user": "U3", "text": "Decision: we move the nightly jobs to the new queue next sprint."},
            ],
            "C2": [],
            "G1": [{"ts": f"{now - 600:.6f}", "user": "U1", "text": "Private plans."}],
        }
        self.replies = {}
        parent = self.history["C1"][1]["ts"]
        self.replies[parent] = [
            {"ts": parent, "user": "U2", "text": self.history["C1"][1]["text"]},
            {"ts": f"{now - 1800:.6f}", "user": "U3", "text": "Found a bug: retries double-charge when the webhook times out.", "thread_ts": parent},
        ]
        self.posted: list[dict] = []

    def add_message(self, channel: str, text: str, user: str = "U1") -> None:
        self.history[channel].append({"ts": f"{time.time():.6f}", "user": user, "text": text})


def create_app(state: SlackState | None = None) -> FastAPI:
    state = state or SlackState()
    app = FastAPI()
    app.state.slack = state

    async def params(request: Request) -> dict:
        data = dict(request.query_params)
        if request.headers.get("content-type", "").startswith("application/json"):
            data.update(await request.json())
        else:
            data.update(dict(await request.form()))
        return data

    def authed(request: Request, data: dict) -> str | None:
        token = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip() or data.get("token")
        return token if token in state.tokens and token not in state.revoked else None

    def err(code: str) -> JSONResponse:
        return JSONResponse({"ok": False, "error": code})

    @app.get("/oauth/v2/authorize")
    def authorize(client_id: str, redirect_uri: str, state_: str | None = None, request: Request = None):
        # Behaves as if the person clicked "Allow" on Slack's page.
        code = secrets.token_hex(8)
        state.codes.add(code)
        query = {"code": code, "state": request.query_params.get("state", "")}
        return RedirectResponse(f"{redirect_uri}?{urlencode(query)}", status_code=302)

    @app.post("/api/oauth.v2.access")
    async def oauth_access(request: Request):
        data = await params(request)
        if data.get("code") not in state.codes:
            return err("invalid_code")
        state.codes.discard(data["code"])
        token = "xoxb-double-" + secrets.token_hex(6)
        state.tokens.add(token)
        return {"ok": True, "access_token": token, "team": {"id": state.team_id, "name": state.team_name}, "scope": "channels:read"}

    @app.api_route("/api/{method}", methods=["GET", "POST"])
    async def method(method: str, request: Request):
        data = await params(request)
        token = authed(request, data)
        if token is None:
            return err("invalid_auth")
        if method == "auth.test":
            return {"ok": True, "team": state.team_name, "team_id": state.team_id, "user": "auto-reporter", "user_id": "UBOT", "bot_id": "BBOT", "url": "https://double.slack.test/"}
        if method == "auth.revoke":
            state.revoked.add(token)
            return {"ok": True, "revoked": True}
        if method == "conversations.list":
            types = data.get("types", "public_channel")
            rows = [
                {"id": c["id"], "name": c["name"], "is_private": c["is_private"], "is_member": "BOT" in c["members"], "num_members": 3}
                for c in state.channels.values()
                if (c["is_private"] and "private_channel" in types and "BOT" in c["members"]) or (not c["is_private"])
            ]
            return {"ok": True, "channels": rows, "response_metadata": {"next_cursor": ""}}
        if method == "conversations.join":
            channel = state.channels.get(data.get("channel"))
            if channel is None:
                return err("channel_not_found")
            if channel["is_private"]:
                return err("method_not_supported_for_channel_type")
            channel["members"].add("BOT")
            return {"ok": True, "channel": {"id": channel["id"]}}
        if method == "conversations.history":
            channel = state.channels.get(data.get("channel"))
            if channel is None:
                return err("channel_not_found")
            if "BOT" not in channel["members"]:
                return err("not_in_channel")
            oldest = float(data.get("oldest") or 0)
            rows = sorted((m for m in state.history[channel["id"]] if float(m["ts"]) > oldest), key=lambda m: -float(m["ts"]))
            limit = int(data.get("limit") or 100)
            start = int(data.get("cursor") or 0)
            page = rows[start:start + limit]
            more = start + limit < len(rows)
            return {"ok": True, "messages": page, "has_more": more, "response_metadata": {"next_cursor": str(start + limit) if more else ""}}
        if method == "conversations.replies":
            return {"ok": True, "messages": state.replies.get(data.get("ts"), [])}
        if method == "users.info":
            name = state.users.get(data.get("user"))
            if name is None:
                return err("user_not_found")
            return {"ok": True, "user": {"id": data["user"], "name": name, "profile": {"display_name": name.capitalize()}}}
        if method == "chat.postMessage":
            channel = state.channels.get(data.get("channel"))
            if channel is None:
                return err("channel_not_found")
            if "BOT" not in channel["members"]:
                return err("not_in_channel")
            ts = f"{time.time():.6f}"
            state.posted.append({"channel": channel["id"], "text": data.get("text", ""), "ts": ts})
            return {"ok": True, "channel": channel["id"], "ts": ts}
        return err("unknown_method")

    return app


class RunningDouble:
    """Runs the double with uvicorn in a background thread (for tests)."""

    def __init__(self, port: int = 0):
        import socket

        import uvicorn

        self.state = SlackState()
        if port == 0:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
        self.port = port
        config = uvicorn.Config(create_app(self.state), host="127.0.0.1", port=port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    @property
    def api_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/api/"

    @property
    def authorize_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/oauth/v2/authorize"

    def __enter__(self):
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                break
            time.sleep(0.05)
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(timeout=5)


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8899)
    args = parser.parse_args()
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
