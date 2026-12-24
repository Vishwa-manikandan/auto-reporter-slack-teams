"""The home screen shows this organization's real, current work and nothing else."""
import time

from app.models.channel import Channel
from app.models.message import Message
from app.models.workspace import Workspace

PASTE = {
    "title": "Standup",
    "messages": [
        {"user": "alice", "text": "We're blocked on the staging cert, can't deploy until it's renewed."},
        {"user": "bob", "text": "I'll update the runbook by Friday."},
        {"user": "carol", "text": "We decided to ship the new billing page next week."},
    ],
}


def test_empty_dashboard_for_a_new_organization(client):
    body = client.get("/api/v1/dashboard").json()
    assert body["latest_report"] is None
    assert body["stats"]["open_blockers"] == 0
    assert body["attention"] == [] and body["priorities"] == [] and body["channels"] == []
    assert body["setup"]["slack_connected"] is False
    assert len(body["activity"]["days"]) == 7


def test_dashboard_reflects_a_report_and_item_changes(client):
    report_id = client.post("/api/v1/reports/from-text", json=PASTE).json()["report_id"]
    body = client.get("/api/v1/dashboard").json()
    assert body["latest_report"]["id"] == report_id
    assert body["stats"]["open_blockers"] == 1
    assert body["attention"][0]["report_id"] == report_id
    assert "staging cert" in body["attention"][0]["quote"]
    action = body["priorities"][0]
    assert action["category"] == "action_item" and action["done"] is False

    client.patch(f"/api/v1/reports/{report_id}/items/{action['id']}", json={"done": True})
    blocker = body["attention"][0]
    client.post(f"/api/v1/reports/{report_id}/items/{blocker['id']}/correction", json={"verdict": "wrong"})
    after = client.get("/api/v1/dashboard").json()
    assert after["stats"]["done_action_items"] == 1
    assert after["stats"]["open_action_items"] == 0
    # Items marked wrong drop off the home screen.
    assert after["stats"]["open_blockers"] == 0 and after["attention"] == []


def test_dashboard_is_scoped_to_the_organization(client, make_client):
    client.post("/api/v1/reports/from-text", json=PASTE)
    rival = make_client("Rival").get("/api/v1/dashboard").json()
    assert rival["latest_report"] is None and rival["attention"] == []


def test_channel_activity_counts_recent_messages(client, session_factory):
    org_id = client.get("/api/v1/account/me").json()["organization"]["id"]
    db = session_factory()
    ws = Workspace(organization_id=org_id, slack_team_id="TDASH", name="Acme", access_token="x")
    db.add(ws)
    db.flush()
    ch = Channel(workspace_id=ws.id, slack_channel_id="CDASH", name="eng", is_selected=True)
    db.add(ch)
    db.flush()
    now = time.time()
    db.add_all([
        Message(channel_id=ch.id, slack_message_ts=f"{now - 60:.6f}", text="today"),
        Message(channel_id=ch.id, slack_message_ts=f"{now - 3600:.6f}", text="today too"),
        Message(channel_id=ch.id, slack_message_ts=f"{now - 30 * 86400:.6f}", text="old"),
    ])
    db.commit()
    db.close()
    body = client.get("/api/v1/dashboard").json()
    assert body["activity"]["messages_7d"] == 2
    assert body["channels"][0]["name"] == "eng"
    assert body["channels"][0]["messages_7d"] == 2
    assert body["setup"]["messages_synced"] == 3


def test_report_search(client):
    client.post("/api/v1/reports/from-text", json=PASTE)
    client.post("/api/v1/reports/from-text", json={**PASTE, "title": "Retro notes"})
    assert [r["title"] for r in client.get("/api/v1/reports?q=retro").json()["reports"]] == ["Retro notes"]
    assert client.get("/api/v1/reports?q=100%25").json()["reports"] == []
