"""Email verification, password reset/change, invitations and team management."""
from datetime import timedelta

from fastapi.testclient import TestClient

from app.core.clock import utcnow
from app.main import app
from app.models.account import AccountToken, Invitation
from app.services import email_service
from tests.conftest import PASSWORD, last_token, signup

NEW_PASSWORD = "a brand new passphrase"


def _login(c: TestClient, email: str, password: str = PASSWORD):
    response = c.post("/api/v1/account/login", json={"email": email, "password": password})
    if response.status_code == 200:
        c.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return response


# --- email verification ----------------------------------------------------------


def test_unverified_account_can_sign_in_but_not_use_the_product(anon_client):
    me = signup(anon_client, "new@example.com", verify=False)
    assert me["account"]["email_verified"] is False
    assert me["verification_email_sent"] is True
    assert anon_client.get("/api/v1/account/me").status_code == 200
    assert anon_client.get("/api/v1/account/setup").json()["email_verified"] is False
    for method, path in [("GET", "/api/v1/reports"), ("GET", "/api/v1/slack/connection"), ("GET", "/api/v1/team"),
                         ("POST", "/api/v1/reports/from-text")]:
        response = anon_client.request(method, path, json={"messages": [{"user": "a", "text": "b"}]})
        assert response.status_code == 403, path
        assert "Confirm your email" in response.json()["detail"]


def test_verification_link_confirms_the_email_once(anon_client):
    signup(anon_client, "v@example.com", verify=False)
    token = last_token("verify", "v@example.com")
    response = anon_client.post("/api/v1/account/verify", json={"token": token})
    assert response.status_code == 200
    assert response.json()["signed_in"] is True
    assert anon_client.get("/api/v1/reports").status_code == 200
    assert anon_client.post("/api/v1/account/verify", json={"token": token}).status_code == 400


def test_verification_link_works_without_being_signed_in(session_factory):
    with TestClient(app) as a:
        signup(a, "other-device@example.com", verify=False)
    token = last_token("verify", "other-device@example.com")
    with TestClient(app) as b:
        response = b.post("/api/v1/account/verify", json={"token": token})
        assert response.status_code == 200
        assert response.json()["signed_in"] is False


def test_resend_invalidates_the_older_link(anon_client):
    signup(anon_client, "r@example.com", verify=False)
    first = last_token("verify")
    assert anon_client.post("/api/v1/account/verify/resend").status_code == 200
    second = last_token("verify")
    assert first != second
    assert anon_client.post("/api/v1/account/verify", json={"token": first}).status_code == 400
    assert anon_client.post("/api/v1/account/verify", json={"token": second}).status_code == 200
    assert anon_client.post("/api/v1/account/verify/resend").json()["already_verified"] is True


def test_resend_is_rate_limited(anon_client):
    signup(anon_client, "spam@example.com", verify=False)
    codes = [anon_client.post("/api/v1/account/verify/resend").status_code for _ in range(6)]
    assert codes[:5] == [200] * 5
    assert codes[5] == 429


def test_expired_verification_link(anon_client, session_factory):
    signup(anon_client, "late@example.com", verify=False)
    token = last_token("verify")
    db = session_factory()
    db.query(AccountToken).update({AccountToken.expires_at: utcnow() - timedelta(minutes=1)})
    db.commit()
    db.close()
    assert anon_client.post("/api/v1/account/verify", json={"token": token}).status_code == 410


# --- passwords ---------------------------------------------------------------------


def test_forgot_password_does_not_reveal_who_has_an_account(anon_client):
    response = anon_client.post("/api/v1/account/password/forgot", json={"email": "nobody@example.com"})
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert email_service.outbox == []


def test_password_reset_flow(session_factory):
    with TestClient(app) as old_browser, TestClient(app) as new_browser:
        signup(old_browser, "forgetful@example.com")
        assert new_browser.post("/api/v1/account/password/forgot", json={"email": "Forgetful@Example.com"}).status_code == 200
        token = last_token("reset", "forgetful@example.com")

        response = new_browser.post("/api/v1/account/password/reset", json={"token": token, "password": NEW_PASSWORD})
        assert response.status_code == 200, response.text
        assert response.json()["signed_in"] is True
        assert new_browser.get("/api/v1/account/me").status_code == 200
        # Every other session is signed out, and the link works once.
        assert old_browser.get("/api/v1/account/me").status_code == 401
        assert new_browser.post("/api/v1/account/password/reset", json={"token": token, "password": NEW_PASSWORD}).status_code == 400

    with TestClient(app) as c:
        assert _login(c, "forgetful@example.com").status_code == 401
        assert _login(c, "forgetful@example.com", NEW_PASSWORD).status_code == 200


def test_password_reset_rejects_weak_password(anon_client):
    signup(anon_client, "weak@example.com")
    anon_client.post("/api/v1/account/password/forgot", json={"email": "weak@example.com"})
    response = anon_client.post("/api/v1/account/password/reset", json={"token": last_token("reset"), "password": "short"})
    assert response.status_code == 422


def test_reset_also_confirms_the_email(anon_client):
    signup(anon_client, "both@example.com", verify=False)
    anon_client.post("/api/v1/account/password/forgot", json={"email": "both@example.com"})
    body = anon_client.post("/api/v1/account/password/reset", json={"token": last_token("reset"), "password": NEW_PASSWORD}).json()
    assert body["account"]["email_verified"] is True


def test_forgot_password_is_rate_limited(anon_client):
    signup(anon_client, "lots@example.com")
    codes = [anon_client.post("/api/v1/account/password/forgot", json={"email": "lots@example.com"}).status_code for _ in range(6)]
    assert codes[5] == 429


def test_change_password_keeps_this_session_and_ends_the_others(session_factory):
    with TestClient(app) as here, TestClient(app) as elsewhere:
        signup(here, "change@example.com")
        _login(elsewhere, "change@example.com")
        wrong = here.post("/api/v1/account/password/change", json={"current_password": "not it at all", "new_password": NEW_PASSWORD})
        assert wrong.status_code == 400
        ok = here.post("/api/v1/account/password/change", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
        assert ok.status_code == 200
        assert here.get("/api/v1/account/me").status_code == 200
        assert elsewhere.get("/api/v1/account/me").status_code == 401


def test_update_profile_name(client):
    assert client.patch("/api/v1/account/profile", json={"name": "  Mona  "}).json()["account"]["name"] == "Mona"
    assert client.patch("/api/v1/account/profile", json={"name": "   "}).status_code == 422


# --- invitations and team --------------------------------------------------------------


def _invite(owner: TestClient, email: str, role: str = "member") -> str:
    response = owner.post("/api/v1/team/invites", json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    assert response.json()["email_sent"] is True
    # Console email isn't real delivery, so the owner also gets the link to share.
    assert "/invite?token=" in response.json()["link"]
    return last_token("invite", email)


def test_invite_a_new_person(client):
    token = _invite(client, "teammate@example.com")
    with TestClient(app) as invitee:
        preview = invitee.get(f"/api/v1/account/invites/{token}").json()
        assert preview["organization"] == "Acme"
        assert preview["has_account"] is False
        bad = invitee.post("/api/v1/account/invites/accept", json={"token": token, "name": "Tia", "password": "short"})
        assert bad.status_code == 422
        joined = invitee.post("/api/v1/account/invites/accept", json={"token": token, "name": "Tia", "password": PASSWORD})
        assert joined.status_code == 200, joined.text
        body = joined.json()
        assert body["organization"]["name"] == "Acme"
        assert body["organization"]["role"] == "member"
        assert body["account"]["email_verified"] is True
        invitee.headers["X-CSRF-Token"] = body["csrf_token"]
        # A member sees the team and the shared reports, but can't manage either.
        assert invitee.get("/api/v1/reports").status_code == 200
        team = invitee.get("/api/v1/team").json()
        assert team["can_manage"] is False and team["invites"] == []
        assert invitee.post("/api/v1/team/invites", json={"email": "x@example.com"}).status_code == 403
        assert invitee.get("/api/v1/auth/slack/install", follow_redirects=False).status_code == 403
        # The link works once.
        assert invitee.get(f"/api/v1/account/invites/{token}").status_code == 404

    members = client.get("/api/v1/team").json()["members"]
    assert [m["email"] for m in members][-1] == "teammate@example.com"
    assert client.get("/api/v1/team").json()["invites"] == []


def test_existing_account_must_sign_in_to_accept(client, make_client):
    other = make_client("Other Co")
    other_email = other.get("/api/v1/account/me").json()["account"]["email"]
    token = _invite(client, other_email)
    with TestClient(app) as stranger:
        refused = stranger.post("/api/v1/account/invites/accept", json={"token": token, "name": "X", "password": PASSWORD})
        assert refused.status_code == 409
        assert "Sign in as" in refused.json()["detail"]

    accepted = other.post("/api/v1/account/invites/accept", json={"token": token})
    assert accepted.status_code == 200, accepted.text
    me = accepted.json()
    assert me["organization"]["name"] == "Acme"
    assert {o["name"] for o in me["organizations"]} == {"Acme", "Other Co"}
    other_org = next(o for o in me["organizations"] if o["name"] == "Other Co")
    switched = other.post("/api/v1/account/switch", json={"organization_id": other_org["id"]})
    assert switched.json()["organization"]["name"] == "Other Co"
    acme_id = next(o for o in me["organizations"] if o["name"] == "Acme")["id"]
    stranger_org = 10_000
    assert other.post("/api/v1/account/switch", json={"organization_id": stranger_org}).status_code == 404
    assert other.post("/api/v1/account/switch", json={"organization_id": acme_id}).status_code == 200


def test_reinvite_replaces_old_link_and_cancel_works(client):
    first = _invite(client, "dup@example.com")
    second = _invite(client, "dup@example.com")
    assert client.get(f"/api/v1/account/invites/{first}").status_code == 404
    invites = client.get("/api/v1/team").json()["invites"]
    assert len(invites) == 1
    assert client.delete(f"/api/v1/team/invites/{invites[0]['id']}").status_code == 200
    assert client.get(f"/api/v1/account/invites/{second}").status_code == 404


def test_expired_invite(client, session_factory):
    token = _invite(client, "slow@example.com")
    db = session_factory()
    db.query(Invitation).update({Invitation.expires_at: utcnow() - timedelta(minutes=1)})
    db.commit()
    db.close()
    with TestClient(app) as c:
        assert c.get(f"/api/v1/account/invites/{token}").status_code == 410


def test_cannot_invite_existing_member(client):
    me = client.get("/api/v1/account/me").json()["account"]["email"]
    assert client.post("/api/v1/team/invites", json={"email": me}).status_code == 409


def test_last_owner_is_protected_and_removed_members_are_signed_out(client):
    token = _invite(client, "second@example.com")
    with TestClient(app) as second:
        body = second.post("/api/v1/account/invites/accept", json={"token": token, "name": "Sam", "password": PASSWORD}).json()
        second.headers["X-CSRF-Token"] = body["csrf_token"]
        members = client.get("/api/v1/team").json()["members"]
        mine = next(m for m in members if m["is_you"])
        theirs = next(m for m in members if not m["is_you"])

        assert client.patch(f"/api/v1/team/members/{mine['id']}", json={"role": "member"}).status_code == 409
        assert client.delete(f"/api/v1/team/members/{mine['id']}").status_code == 409

        assert client.patch(f"/api/v1/team/members/{theirs['id']}", json={"role": "owner"}).json()["role"] == "owner"
        assert second.get("/api/v1/team").json()["can_manage"] is True
        assert client.patch(f"/api/v1/team/members/{theirs['id']}", json={"role": "member"}).status_code == 200

        assert client.delete(f"/api/v1/team/members/{theirs['id']}").status_code == 200
        assert second.get("/api/v1/reports").status_code == 401


def test_team_endpoints_are_scoped_to_the_organization(client, make_client):
    _invite(client, "scoped@example.com")
    invite_id = client.get("/api/v1/team").json()["invites"][0]["id"]
    member_id = client.get("/api/v1/team").json()["members"][0]["id"]
    rival = make_client("Rival")
    assert rival.delete(f"/api/v1/team/invites/{invite_id}").status_code == 404
    assert rival.delete(f"/api/v1/team/members/{member_id}").status_code == 404
    assert rival.patch(f"/api/v1/team/members/{member_id}", json={"role": "member"}).status_code == 404
    assert len(rival.get("/api/v1/team").json()["members"]) == 1
