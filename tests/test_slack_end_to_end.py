"""The whole Slack path against a local Slack stand-in: connect, choose, sync, report, post, schedule.

The app's real Slack client, OAuth exchange and HTTP calls run unchanged; only
the address of "Slack" differs.
"""
from datetime import timedelta
from urllib.parse import urlparse

import httpx
import pytest
from cryptography.fernet import Fernet

from app.core.clock import utcnow
from app.core.config import settings
from app.models.schedule import ReportSchedule
from app.services import email_service, scheduler
from tests.slack_double import RunningDouble


@pytest.fixture()
def slack(monkeypatch):
    # Talk to the local double directly. slack_sdk uses HTTPS_PROXY and ignores NO_PROXY.
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    with RunningDouble() as double:
        monkeypatch.setattr(settings, "SLACK_API_URL", double.api_url)
        monkeypatch.setattr(settings, "SLACK_AUTHORIZE_URL", double.authorize_url)
        monkeypatch.setattr(settings, "SLACK_CLIENT_ID", "1.2")
        monkeypatch.setattr(settings, "SLACK_CLIENT_SECRET", "secret")
        monkeypatch.setattr(settings, "SLACK_REDIRECT_URI", "http://testserver/api/v1/auth/slack/callback")
        monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
        yield double


def connect(client, double) -> None:
    to_slack = client.get("/api/v1/auth/slack/install", follow_redirects=False)
    assert to_slack.status_code in (302, 307)
    assert to_slack.headers["location"].startswith(double.authorize_url)
    # The person approves on Slack's page; Slack sends the browser back with a code.
    back = httpx.get(to_slack.headers["location"], follow_redirects=False)
    callback = urlparse(back.headers["location"])
    done = client.get(f"{callback.path}?{callback.query}", follow_redirects=False)
    assert done.status_code == 303
    assert "slack=connected" in done.headers["location"], done.headers["location"]


def choose(client, *names) -> dict:
    channels = {c["name"]: c for c in client.get("/api/v1/slack/channels").json()["channels"]}
    result = client.post("/api/v1/slack/channels/select", json={"channel_ids": [channels[n]["id"] for n in names]})
    assert result.status_code == 200, result.text
    return channels


def test_connect_choose_sync_report_and_post(client, slack):
    connect(client, slack)
    status = client.get("/api/v1/slack/connection").json()
    assert status["connected"] is True

    channels = choose(client, "eng-platform", "launch")
    assert "leadership" not in channels  # private channels appear only once the app is invited
    assert "BOT" in slack.state.channels["C1"]["members"]  # public channels are joined for you

    synced = client.post("/api/v1/sync/start").json()["results"]
    eng = next(r for r in synced if r["channel_name"] == "eng-platform")
    assert eng["status"] == "completed"
    assert eng["new_messages"] == 4  # three messages and one thread reply

    eng_id = channels["eng-platform"]["id"]
    report = client.post(f"/api/v1/reports/daily?channel_id={eng_id}").json()
    categories = {i["category"] for i in report["items"]}
    assert {"blocker", "action_item", "decision", "bug"} <= categories
    speakers = {ref["speaker"] for i in report["items"] for ref in i["source_references"]}
    assert "Priya" in speakers  # names, not Slack user ids

    posted = client.post("/api/v1/slack/post", json={"report_id": report["report_id"]})
    assert posted.status_code == 200, posted.text
    assert slack.state.posted[-1]["channel"] == "C1"
    assert "staging TLS cert" in slack.state.posted[-1]["text"]

    # A second sync only brings in what's new.
    slack.state.add_message("C1", "Action item: Sam to rotate the billing sandbox key today.", user="U3")
    again = client.post(f"/api/v1/sync/start?channel_id={eng_id}").json()["results"][0]
    assert again["new_messages"] == 1


def test_sync_explains_when_the_app_was_removed_from_a_channel(client, slack):
    connect(client, slack)
    channels = choose(client, "launch")
    slack.state.channels["C2"]["members"].clear()
    result = client.post(f"/api/v1/sync/start?channel_id={channels['launch']['id']}").json()["results"][0]
    assert result["status"] == "failed"
    assert "/invite @Auto-Reporter" in result["error"]


def test_schedule_runs_and_shares_the_report(client, slack, session_factory):
    connect(client, slack)
    channels = choose(client, "eng-platform")
    eng_id = channels["eng-platform"]["id"]

    saved = client.put(f"/api/v1/schedules/{eng_id}", json={"frequency": "daily", "hour": 9, "post_to_slack": True, "email_team": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["schedule"]["next_run_at"]

    # Make it due, then let the scheduler pick it up as it would each minute.
    db = session_factory()
    db.query(ReportSchedule).update({ReportSchedule.next_run_at: utcnow() - timedelta(minutes=1)})
    db.commit()
    db.close()
    email_service.outbox.clear()
    import asyncio

    assert asyncio.run(scheduler.tick(session_factory)) == 1
    assert asyncio.run(scheduler.tick(session_factory)) == 0  # claimed once, not twice

    row = client.get("/api/v1/schedules").json()["channels"][0]["schedule"]
    assert row["last_status"] == "ok", row["last_error"]
    assert row["last_report_id"]
    assert slack.state.posted and slack.state.posted[-1]["channel"] == "C1"
    assert any("staging TLS cert" in e.text for e in email_service.outbox)
    next_run = row["next_run_at"]
    assert next_run and next_run > utcnow().isoformat()


def test_schedule_with_nothing_new_is_skipped_not_failed(client, slack):
    connect(client, slack)
    channels = choose(client, "launch")
    launch_id = channels["launch"]["id"]
    client.put(f"/api/v1/schedules/{launch_id}", json={"frequency": "daily", "hour": 9})
    ran = client.post(f"/api/v1/schedules/{launch_id}/run").json()
    assert ran["result"]["status"] == "skipped"
    assert "nothing to report" in ran["schedule"]["last_error"]
    assert slack.state.posted == []


def test_disconnect_revokes_the_token_at_slack(client, slack):
    connect(client, slack)
    workspace_id = client.get("/api/v1/account/setup").json()["workspace_id"]
    result = client.post(f"/api/v1/auth/workspaces/{workspace_id}/disconnect").json()
    assert result["revoked"] is True
    assert slack.state.revoked
