"""Organization settings, export, deletion, account deletion and schedule timing."""
from datetime import datetime

from fastapi.testclient import TestClient

from app.main import app
from app.models.account import Account, Organization
from app.models.channel import Channel
from app.models.report import Report
from app.models.schedule import ReportSchedule
from app.models.workspace import Workspace
from app.services.scheduler import next_run
from tests.conftest import PASSWORD, last_token

PASTE = {"title": "Standup", "messages": [{"user": "alice", "text": "We're blocked on the staging cert."}]}


def _channel(session_factory, org_id: int, name: str = "eng") -> int:
    db = session_factory()
    ws = Workspace(organization_id=org_id, slack_team_id=f"T{name}", name="Acme", access_token=None)
    db.add(ws)
    db.flush()
    ch = Channel(workspace_id=ws.id, slack_channel_id=f"C{name}", name=name, is_selected=True)
    db.add(ch)
    db.commit()
    cid = ch.id
    db.close()
    return cid


def _org_id(client) -> int:
    return client.get("/api/v1/account/me").json()["organization"]["id"]


# --- timing --------------------------------------------------------------------


def test_next_run_daily_and_weekly_in_local_time():
    s = ReportSchedule(frequency="daily", hour=9, minute=30, weekday=0)
    # 2027-03-01 02:00 UTC is 07:30 in Kolkata; next 09:30 local is 04:00 UTC the same day.
    assert next_run(s, "Asia/Kolkata", after=datetime(2027, 3, 1, 2, 0)) == datetime(2027, 3, 1, 4, 0)
    # Already past today's time: tomorrow.
    assert next_run(s, "Asia/Kolkata", after=datetime(2027, 3, 1, 5, 0)) == datetime(2027, 3, 2, 4, 0)
    weekly = ReportSchedule(frequency="weekly", hour=9, minute=0, weekday=4)  # Friday
    assert next_run(weekly, "UTC", after=datetime(2027, 3, 1, 12, 0)) == datetime(2027, 3, 5, 9, 0)


def test_next_run_keeps_local_hour_across_daylight_saving():
    s = ReportSchedule(frequency="daily", hour=9, minute=0, weekday=0)
    # New York moves to summer time on 2027-03-14.
    assert next_run(s, "America/New_York", after=datetime(2027, 3, 13, 15, 0)) == datetime(2027, 3, 14, 13, 0)
    assert next_run(s, "America/New_York", after=datetime(2027, 3, 12, 15, 0)) == datetime(2027, 3, 13, 14, 0)


def test_unknown_time_zone_falls_back_to_utc():
    s = ReportSchedule(frequency="daily", hour=9, minute=0, weekday=0)
    assert next_run(s, "Mars/Olympus", after=datetime(2027, 3, 1, 0, 0)) == datetime(2027, 3, 1, 9, 0)


# --- schedules API -----------------------------------------------------------


def test_owner_saves_schedule_member_only_reads(client, session_factory):
    cid = _channel(session_factory, _org_id(client))
    saved = client.put(f"/api/v1/schedules/{cid}", json={"frequency": "weekly", "weekday": 4, "hour": 16, "minute": 30})
    assert saved.status_code == 200, saved.text
    assert saved.json()["schedule"]["description"] == "Every Friday at 16:30"
    assert client.put(f"/api/v1/schedules/{cid}", json={"hour": 24}).status_code == 422

    client.post("/api/v1/team/invites", json={"email": "member@example.com"})
    with TestClient(app) as member:
        body = member.post("/api/v1/account/invites/accept",
                           json={"token": last_token("invite", "member@example.com"), "name": "M", "password": PASSWORD}).json()
        member.headers["X-CSRF-Token"] = body["csrf_token"]
        listing = member.get("/api/v1/schedules").json()
        assert listing["can_manage"] is False
        assert listing["channels"][0]["schedule"]["frequency"] == "weekly"
        assert member.put(f"/api/v1/schedules/{cid}", json={"hour": 8}).status_code == 403
        assert member.post(f"/api/v1/schedules/{cid}/run").status_code == 403

    paused = client.put(f"/api/v1/schedules/{cid}", json={"frequency": "daily", "enabled": False}).json()
    assert paused["schedule"]["next_run_at"] is None
    assert client.delete(f"/api/v1/schedules/{cid}").json()["schedule"] is None


def test_schedules_are_scoped_to_the_organization(client, make_client, session_factory):
    cid = _channel(session_factory, _org_id(client))
    client.put(f"/api/v1/schedules/{cid}", json={})
    rival = make_client("Rival")
    assert rival.get("/api/v1/schedules").json()["channels"] == []
    assert rival.put(f"/api/v1/schedules/{cid}", json={}).status_code == 404
    assert rival.delete(f"/api/v1/schedules/{cid}").status_code == 404
    assert rival.post(f"/api/v1/schedules/{cid}/run").status_code == 404


def test_run_now_records_a_failure_with_its_reason(client, session_factory):
    cid = _channel(session_factory, _org_id(client))  # workspace has no Slack token
    client.put(f"/api/v1/schedules/{cid}", json={})
    ran = client.post(f"/api/v1/schedules/{cid}/run").json()
    assert ran["result"]["status"] == "failed"
    assert "not connected" in ran["schedule"]["last_error"]


# --- organization ---------------------------------------------------------------


def test_signup_uses_the_browsers_time_zone(anon_client):
    response = anon_client.post("/api/v1/account/signup", json={
        "email": "tz@example.com", "password": PASSWORD, "name": "T", "organization_name": "TZ", "timezone": "Asia/Kolkata"})
    assert response.json()["organization"]["timezone"] == "Asia/Kolkata"


def test_update_name_and_time_zone_moves_schedules(client, session_factory):
    cid = _channel(session_factory, _org_id(client))
    before = client.put(f"/api/v1/schedules/{cid}", json={"hour": 9}).json()["schedule"]["next_run_at"]
    updated = client.patch("/api/v1/organization", json={"name": "Acme Ops", "timezone": "Asia/Tokyo"})
    assert updated.status_code == 200, updated.text
    assert updated.json() == {"id": _org_id(client), "name": "Acme Ops", "timezone": "Asia/Tokyo", "can_manage": True}
    after = client.get("/api/v1/schedules").json()["channels"][0]["schedule"]["next_run_at"]
    assert after != before
    assert client.patch("/api/v1/organization", json={"timezone": "Not/AZone"}).status_code == 422
    assert client.patch("/api/v1/organization", json={"name": "  "}).status_code == 422


def test_export_contains_the_organizations_data_and_no_tokens(client, session_factory):
    client.post("/api/v1/reports/from-text", json=PASTE)
    response = client.get("/api/v1/organization/export")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    data = response.json()
    assert data["format"] == "auto-reporter-export/1"
    assert data["reports"][0]["items"][0]["category"] == "blocker"
    assert data["members"][0]["role"] == "owner"
    assert "access_token" not in response.text


def test_delete_organization_removes_everything(client, make_client, session_factory):
    org_id = _org_id(client)
    _channel(session_factory, org_id)
    client.post("/api/v1/reports/from-text", json=PASTE)
    rival = make_client("Rival")
    rival.post("/api/v1/reports/from-text", json=PASTE)

    assert client.post("/api/v1/organization/delete", json={"confirm_name": "Wrong", "password": PASSWORD}).status_code == 400
    assert client.post("/api/v1/organization/delete", json={"confirm_name": "Acme", "password": "not my password"}).status_code == 400
    assert client.post("/api/v1/organization/delete", json={"confirm_name": "Acme", "password": PASSWORD}).status_code == 200
    assert client.get("/api/v1/account/me").status_code == 401

    db = session_factory()
    assert db.get(Organization, org_id) is None
    assert db.query(Report).filter(Report.organization_id == org_id).count() == 0
    assert db.query(Workspace).filter(Workspace.organization_id == org_id).count() == 0
    db.close()
    assert len(rival.get("/api/v1/reports").json()["reports"]) == 1


def test_delete_account(client, session_factory):
    email = client.get("/api/v1/account/me").json()["account"]["email"]
    client.post("/api/v1/team/invites", json={"email": "second@example.com"})
    with TestClient(app) as second:
        body = second.post("/api/v1/account/invites/accept",
                           json={"token": last_token("invite", "second@example.com"), "name": "S", "password": PASSWORD}).json()
        second.headers["X-CSRF-Token"] = body["csrf_token"]
        # The only owner of a team with other people can't just leave.
        blocked = client.post("/api/v1/account/delete", json={"password": PASSWORD})
        assert blocked.status_code == 409 and "only owner" in blocked.json()["detail"]
        # A member can delete their account; the organization stays.
        assert second.post("/api/v1/account/delete", json={"password": "wrong password"}).status_code == 400
        assert second.post("/api/v1/account/delete", json={"password": PASSWORD}).json()["deleted_organizations"] == 0
    # Now alone, the owner's account goes and takes the organization with it.
    assert client.post("/api/v1/account/delete", json={"password": PASSWORD}).json()["deleted_organizations"] == 1
    db = session_factory()
    assert db.query(Account).filter(Account.email == email).count() == 0
    assert db.query(Organization).count() == 0
    db.close()


def test_dashboard_shows_the_next_automatic_report(client, session_factory):
    assert client.get("/api/v1/dashboard").json()["next_schedule"] is None
    cid = _channel(session_factory, _org_id(client))
    client.put(f"/api/v1/schedules/{cid}", json={"frequency": "weekly", "weekday": 0, "hour": 8})
    upcoming = client.get("/api/v1/dashboard").json()["next_schedule"]
    assert upcoming["channel_name"] == "eng" and upcoming["description"] == "Every Monday at 08:00"
    assert upcoming["next_run_at"]


def test_odd_time_zone_names_are_refused_or_ignored_not_errors(client, anon_client):
    for bad in ["a" * 300, "../../etc/passwd", "Asia"]:
        assert client.patch("/api/v1/organization", json={"timezone": bad}).status_code == 422
    signup = anon_client.post("/api/v1/account/signup", json={
        "email": "long@example.com", "password": PASSWORD, "name": "L", "organization_name": "L", "timezone": "b" * 300})
    assert signup.status_code in (200, 201, 422)
    if signup.status_code != 422:
        assert signup.json()["organization"]["timezone"] == "UTC"
