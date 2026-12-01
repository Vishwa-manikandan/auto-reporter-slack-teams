"""The real path: connect Slack, choose a channel, sync it, report on it."""
import time
from unittest.mock import AsyncMock, patch

import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.models.workspace import Workspace
from app.services.encryption_service import EncryptionService


@pytest.fixture()
def connected(client, session_factory, monkeypatch):
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "AI_PROVIDER", "rules")
    org_id = client.get("/api/v1/account/me").json()["organization"]["id"]
    db = session_factory()
    db.add(Workspace(organization_id=org_id, slack_team_id="T1", name="Acme",
                     access_token=EncryptionService().encrypt("xoxb-acme")))
    db.commit()
    db.close()

    slack = AsyncMock()
    slack.client = AsyncMock()
    now = time.time()
    slack.get_channels.return_value = [{"id": "C1", "name": "eng"}]
    slack.get_channel_history.return_value = [
        {"ts": f"{now - 60:.6f}", "user": "U2", "text": "Sam will renew the staging cert today."},
        {"ts": f"{now - 120:.6f}", "user": "U1", "text": "We're blocked on the staging cert."},
        {"ts": f"{now - 3 * 86400:.6f}", "user": "U1", "text": "We're blocked on an old thing."},
    ]
    names = {"U1": "alice", "U2": "sam"}
    slack.client.users_info.side_effect = lambda user: {"user": {"name": names[user], "profile": {}}}
    with patch("app.core.tenancy.SlackService", return_value=slack), \
         patch("app.services.sync_service.SlackServiceFactory.from_workspace", return_value=slack):
        yield slack


def test_connect_pick_sync_report(client, connected):
    channel = client.get("/api/v1/slack/channels").json()["channels"][0]
    assert client.post("/api/v1/slack/channels/select", json={"channel_ids": [channel["id"]]}).status_code == 200

    synced = client.post("/api/v1/sync/start").json()["results"][0]
    assert synced["status"] == "completed" and synced["new_messages"] == 3

    status = client.get("/api/v1/sync/status").json()["channels"][0]
    assert status["channel_name"] == "eng" and status["message_count"] == 3

    report = client.post("/api/v1/reports/daily").json()
    assert report["report"]["title"] == "Daily report: #eng"
    assert report["report"]["report_data"]["message_count"] == 2  # the 3-day-old message is outside the day
    blocker = next(i for i in report["items"] if i["category"] == "blocker")
    source = blocker["source_references"][0]
    assert source["speaker"] == "alice"
    assert source["quote"] == "We're blocked on the staging cert."
    action = next(i for i in report["items"] if i["category"] == "action_item")
    assert action["assignee"] == "sam"

    weekly = client.post("/api/v1/reports/weekly").json()
    assert weekly["report"]["report_data"]["message_count"] == 3

    # Asking again returns the same report instead of a duplicate, unless regenerating.
    again = client.post("/api/v1/reports/daily").json()
    assert again["report_id"] == report["report_id"]
    fresh = client.post(f"/api/v1/reports/{report['report_id']}/regenerate").json()
    assert fresh["report_id"] != report["report_id"]
    assert client.get(f"/api/v1/reports/{report['report_id']}").status_code == 404


def test_report_without_messages_explains_what_to_do(client, connected):
    connected.get_channel_history.return_value = []
    channel = client.get("/api/v1/slack/channels").json()["channels"][0]
    client.post("/api/v1/slack/channels/select", json={"channel_ids": [channel["id"]]})
    response = client.post("/api/v1/reports/daily")
    assert response.status_code == 409
    assert "Sync the channel" in response.json()["detail"]


def test_report_without_channel_explains_what_to_do(client):
    response = client.post("/api/v1/reports/daily")
    assert response.status_code == 400
    assert "channel" in response.json()["detail"].lower()
