"""Slack endpoints act only with the caller's own organization's Slack connection."""
from unittest.mock import AsyncMock, patch

import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.models.channel import Channel
from app.models.workspace import Workspace
from app.services.encryption_service import EncryptionService
from app.services.slack_service import SlackPermissionError, SlackRateLimitError, SlackServiceError


@pytest.fixture()
def fernet_key(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", key)
    return key


def connect_workspace(client, session_factory, team_id="T1") -> int:
    org_id = client.get("/api/v1/account/me").json()["organization"]["id"]
    db = session_factory()
    workspace = Workspace(
        organization_id=org_id, slack_team_id=team_id, name="Acme Slack",
        access_token=EncryptionService().encrypt("xoxb-acme"),
    )
    db.add(workspace)
    db.commit()
    workspace_id = workspace.id
    db.close()
    return workspace_id


@pytest.fixture()
def slack_mock():
    with patch("app.core.tenancy.SlackService") as cls:
        service = AsyncMock()
        service.client = AsyncMock()
        cls.return_value = service
        yield cls, service


def test_status_when_not_connected(client):
    response = client.get("/api/v1/slack/connection")
    assert response.status_code == 200
    assert response.json() == {"connected": False, "workspace": None}


def test_status_uses_this_organizations_token(client, session_factory, fernet_key, slack_mock):
    cls, service = slack_mock
    connect_workspace(client, session_factory)
    service.get_workspace_info.return_value = {"team": "Acme Slack", "team_id": "T1"}
    response = client.get("/api/v1/slack/connection")
    assert response.status_code == 200
    assert response.json()["connected"] is True
    cls.assert_called_once_with(token="xoxb-acme")


@pytest.mark.parametrize(
    "error, code",
    [(SlackPermissionError("missing_scope"), 403), (SlackRateLimitError("ratelimited"), 429), (SlackServiceError("boom"), 502)],
)
def test_status_maps_slack_errors(client, session_factory, fernet_key, slack_mock, error, code):
    _, service = slack_mock
    connect_workspace(client, session_factory)
    service.get_workspace_info.side_effect = error
    assert client.get("/api/v1/slack/connection").status_code == code


def test_channels_require_a_connection(client):
    response = client.get("/api/v1/slack/channels")
    assert response.status_code == 409
    assert "Connect your Slack" in response.json()["detail"]


def test_channels_are_saved_and_can_be_selected(client, session_factory, fernet_key, slack_mock):
    _, service = slack_mock
    connect_workspace(client, session_factory)
    service.get_channels.return_value = [
        {"id": "C1", "name": "general", "is_private": False},
        {"id": "C2", "name": "secret", "is_private": True},
        {"id": "C3", "name": "old", "is_archived": True},
    ]
    listed = client.get("/api/v1/slack/channels").json()["channels"]
    assert [c["name"] for c in listed] == ["general", "secret"]

    general = next(c for c in listed if c["name"] == "general")
    selected = client.post("/api/v1/slack/channels/select", json={"channel_ids": [general["id"]]})
    assert selected.status_code == 200
    assert [c["name"] for c in selected.json()["selected"]] == ["general"]
    service.client.conversations_join.assert_awaited_once_with(channel="C1")

    # Listing again keeps the choice.
    again = client.get("/api/v1/slack/channels").json()["channels"]
    assert next(c for c in again if c["name"] == "general")["is_selected"] is True


def test_cannot_select_another_organizations_channel(client, make_client, session_factory, fernet_key, slack_mock):
    _, service = slack_mock
    other = make_client("Rival")
    connect_workspace(other, session_factory, team_id="T2")
    service.get_channels.return_value = [{"id": "C9", "name": "rival-general"}]
    rival_channel = other.get("/api/v1/slack/channels").json()["channels"][0]["id"]

    response = client.post("/api/v1/slack/channels/select", json={"channel_ids": [rival_channel]})
    assert response.status_code == 404


def test_post_report_to_selected_channel(client, session_factory, fernet_key, slack_mock):
    _, service = slack_mock
    workspace_id = connect_workspace(client, session_factory)
    db = session_factory()
    channel = Channel(workspace_id=workspace_id, slack_channel_id="C1", name="general", is_selected=True)
    db.add(channel)
    db.commit()
    channel_id = channel.id
    db.close()

    report = client.post(
        "/api/v1/reports/from-text", json={"messages": [{"user": "a", "text": "We are blocked on the deploy."}]}
    ).json()
    service.client.chat_postMessage.return_value = {"ok": True, "ts": "1.2"}
    response = client.post("/api/v1/slack/post", json={"report_id": report["report_id"], "channel_id": channel_id})
    assert response.status_code == 200, response.text
    service.client.chat_postMessage.assert_awaited_once()
    assert service.client.chat_postMessage.await_args.kwargs["channel"] == "C1"
