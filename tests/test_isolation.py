"""Every customer endpoint needs a session, and no organization can reach another's data."""
import re
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.main import app
from app.models.channel import Channel
from app.models.message import Message
from app.models.oauth_state import OAuthState
from app.models.workspace import Workspace

# Public by design: signing up/in, and links people open from emails, which are
# authorized by the token in them. The Slack callback redirects instead of 401.
PUBLIC = {
    ("POST", "/api/v1/account/signup"),
    ("POST", "/api/v1/account/login"),
    ("POST", "/api/v1/account/verify"),
    ("POST", "/api/v1/account/password/forgot"),
    ("POST", "/api/v1/account/password/reset"),
    ("GET", "/api/v1/account/invites/{token}"),
    ("POST", "/api/v1/account/invites/accept"),
    ("GET", "/api/v1/auth/slack/callback"),
}
PAYLOAD = {"messages": [{"user": "alice", "text": "We're blocked on the staging cert."}], "title": "Private"}


def _api_routes():
    # Read from the OpenAPI schema: newer FastAPI versions mount included routers
    # lazily, so app.routes does not list them.
    for path, operations in app.openapi()["paths"].items():
        if path.startswith("/api/v1"):
            for method in operations:
                yield method.upper(), path


ROUTES = sorted(set(_api_routes()))


def test_route_list_is_complete():
    # Guards against this test silently checking nothing.
    assert len(ROUTES) >= 30


@pytest.mark.parametrize("method, path", ROUTES)
def test_every_api_route_requires_sign_in(anon_client, method, path):
    url = re.sub(r"\{[^}]+\}", "1", path)
    response = anon_client.request(method, url, follow_redirects=False)
    if (method, path) in PUBLIC:
        # Reachable without a session, but never succeeds without valid input.
        assert response.status_code in (303, 404, 422), f"{method} {path} -> {response.status_code}"
        if response.status_code == 303:
            assert "reason=signed_out" in response.headers["location"]
        return
    assert response.status_code == 401, f"{method} {path} -> {response.status_code}"


def test_reports_are_invisible_to_other_organizations(client, make_client):
    report_id = client.post("/api/v1/reports/from-text", json=PAYLOAD).json()["report_id"]
    item_id = client.get(f"/api/v1/reports/{report_id}").json()["items"][0]["id"]
    rival = make_client("Rival")

    assert rival.get("/api/v1/reports").json()["reports"] == []
    assert rival.get(f"/api/v1/reports/{report_id}").status_code == 404
    assert rival.get(f"/api/v1/reports/{report_id}/export").status_code == 404
    assert rival.get(f"/api/v1/reports/{report_id}/corrections").status_code == 404
    assert rival.patch(f"/api/v1/reports/{report_id}/items/{item_id}", json={"done": True}).status_code == 404
    assert rival.post(f"/api/v1/reports/{report_id}/items/{item_id}/correction", json={"verdict": "wrong"}).status_code == 404
    assert rival.delete(f"/api/v1/reports/{report_id}/items/{item_id}").status_code == 404
    assert rival.delete(f"/api/v1/reports/{report_id}").status_code == 404
    assert rival.post("/api/v1/slack/post", json={"report_id": report_id, "text": "x"}).status_code == 404

    # The owner still has it, untouched.
    owner_view = client.get(f"/api/v1/reports/{report_id}").json()
    assert owner_view["items"][0]["done"] is False
    assert len(client.get("/api/v1/reports").json()["reports"]) == 1


def test_synced_messages_are_invisible_to_other_organizations(client, make_client, session_factory):
    org_id = client.get("/api/v1/account/me").json()["organization"]["id"]
    db = session_factory()
    workspace = Workspace(organization_id=org_id, slack_team_id="TA", name="A")
    db.add(workspace)
    db.flush()
    channel = Channel(workspace_id=workspace.id, slack_channel_id="CA", name="a", is_selected=True)
    db.add(channel)
    db.flush()
    db.add(Message(channel_id=channel.id, slack_message_ts="1.0", text="secret plan"))
    db.commit()
    channel_id = channel.id
    db.close()

    assert client.get(f"/api/v1/sync/messages?channel_id={channel_id}").json()["count"] == 1
    rival = make_client("Rival")
    assert rival.get(f"/api/v1/sync/messages?channel_id={channel_id}").status_code == 404
    assert rival.get("/api/v1/sync/status").json()["channels"] == []
    assert rival.post(f"/api/v1/sync/start?channel_id={channel_id}").status_code == 404
    assert rival.post(f"/api/v1/reports/daily?channel_id={channel_id}").status_code == 404


# --- Slack OAuth is bound to the organization that started it -----------------

@pytest.fixture()
def oauth_settings(monkeypatch):
    monkeypatch.setattr(settings, "SLACK_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "SLACK_CLIENT_SECRET", "secret")
    monkeypatch.setattr(settings, "SLACK_REDIRECT_URI", "https://app.example.com/api/v1/auth/slack/callback")
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())


def _start_install(c) -> str:
    response = c.get("/api/v1/auth/slack/install", follow_redirects=False)
    assert response.status_code in (302, 307), response.text
    return re.search(r"state=([^&]+)", response.headers["location"]).group(1)


def _slack_exchange(team_id="T42"):
    response = MagicMock(status_code=200)
    response.json.return_value = {"ok": True, "access_token": "xoxb-new", "team": {"id": team_id, "name": "Team"}}
    client = AsyncMock()
    client.post.return_value = response
    ctx = AsyncMock()
    ctx.__aenter__.return_value = client
    return patch("app.api.auth.httpx.AsyncClient", return_value=ctx)


def test_oauth_connects_slack_to_the_signed_in_organization(client, oauth_settings, session_factory):
    state = _start_install(client)
    with _slack_exchange():
        response = client.get(f"/api/v1/auth/slack/callback?code=abc&state={state}", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/?slack=connected#/setup"
    org_id = client.get("/api/v1/account/me").json()["organization"]["id"]
    db = session_factory()
    assert db.query(Workspace).filter(Workspace.slack_team_id == "T42").one().organization_id == org_id
    db.close()


def test_oauth_state_cannot_be_used_by_another_organization(client, make_client, oauth_settings, session_factory):
    state = _start_install(client)
    rival = make_client("Rival")
    with _slack_exchange():
        response = rival.get(f"/api/v1/auth/slack/callback?code=abc&state={state}", follow_redirects=False)
    assert response.status_code == 303
    assert "slack=error&reason=invalid_state" in response.headers["location"]
    db = session_factory()
    assert db.query(Workspace).count() == 0
    assert db.query(OAuthState).one().used is False
    db.close()


def test_slack_workspace_cannot_be_taken_over_by_another_organization(client, make_client, oauth_settings):
    with _slack_exchange("TSAME"):
        client.get(f"/api/v1/auth/slack/callback?code=a&state={_start_install(client)}", follow_redirects=False)
        rival = make_client("Rival")
        response = rival.get(f"/api/v1/auth/slack/callback?code=b&state={_start_install(rival)}", follow_redirects=False)
    assert response.status_code == 303
    assert "reason=other_org" in response.headers["location"]
