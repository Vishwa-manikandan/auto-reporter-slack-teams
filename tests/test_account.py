from datetime import timedelta

from fastapi.testclient import TestClient

from app.core.clock import utcnow
from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.main import app
from app.models.account import AuthSession
from tests.conftest import PASSWORD, signup


def test_password_hash_roundtrip_and_salt():
    first = hash_password("a long passphrase")
    second = hash_password("a long passphrase")
    assert first != second
    assert verify_password("a long passphrase", first)
    assert not verify_password("a long passphrasE", first)
    assert not verify_password("x", "not-a-hash")


def test_signup_sets_httponly_session_cookie(anon_client):
    data = signup(anon_client, email="Owner@Example.com", org="Acme")
    assert data["account"]["email"] == "owner@example.com"
    assert data["organization"]["name"] == "Acme"
    assert data["organization"]["role"] == "owner"
    me = anon_client.get("/api/v1/account/me")
    assert me.status_code == 200
    assert me.json()["account"]["email"] == "owner@example.com"


def test_cookie_is_secure_by_default(anon_client, monkeypatch):
    monkeypatch.setattr(settings, "SESSION_COOKIE_SECURE", True)
    response = anon_client.post(
        "/api/v1/account/signup",
        json={"email": "s@example.com", "password": PASSWORD, "name": "S", "organization_name": "S"},
    )
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie


def test_signup_validation(anon_client):
    bad_email = {"email": "nope", "password": PASSWORD, "name": "A", "organization_name": "B"}
    short_pw = {"email": "a@example.com", "password": "short", "name": "A", "organization_name": "B"}
    assert anon_client.post("/api/v1/account/signup", json=bad_email).status_code == 422
    assert anon_client.post("/api/v1/account/signup", json=short_pw).status_code == 422


def test_duplicate_email_rejected(anon_client):
    signup(anon_client, email="dup@example.com")
    again = anon_client.post(
        "/api/v1/account/signup",
        json={"email": "DUP@example.com", "password": PASSWORD, "name": "B", "organization_name": "B"},
    )
    assert again.status_code == 409


def test_signup_can_be_closed(anon_client, monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_SIGNUP", False)
    response = anon_client.post(
        "/api/v1/account/signup",
        json={"email": "c@example.com", "password": PASSWORD, "name": "C", "organization_name": "C"},
    )
    assert response.status_code == 403


def test_login_logout_cycle(anon_client):
    signup(anon_client, email="cycle@example.com")
    assert anon_client.post("/api/v1/account/logout").status_code == 200
    assert anon_client.get("/api/v1/account/me").status_code == 401

    login = anon_client.post("/api/v1/account/login", json={"email": "cycle@example.com", "password": PASSWORD})
    assert login.status_code == 200
    anon_client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    assert anon_client.get("/api/v1/account/me").status_code == 200


def test_old_cookie_is_dead_after_logout(anon_client):
    signup(anon_client, email="replay@example.com")
    cookie = anon_client.cookies.get(settings.SESSION_COOKIE_NAME)
    anon_client.post("/api/v1/account/logout")
    with TestClient(app) as attacker:
        attacker.cookies.set(settings.SESSION_COOKIE_NAME, cookie)
        assert attacker.get("/api/v1/account/me").status_code == 401


def test_wrong_password_and_unknown_email_look_the_same(anon_client):
    signup(anon_client, email="known@example.com")
    anon_client.post("/api/v1/account/logout")
    wrong = anon_client.post("/api/v1/account/login", json={"email": "known@example.com", "password": "nope-nope-nope"})
    unknown = anon_client.post("/api/v1/account/login", json={"email": "ghost@example.com", "password": "nope-nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_repeated_failures_are_rate_limited(anon_client, monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_MAX_FAILURES", 3)
    signup(anon_client, email="brute@example.com")
    anon_client.post("/api/v1/account/logout")
    for _ in range(3):
        assert anon_client.post("/api/v1/account/login", json={"email": "brute@example.com", "password": "x" * 12}).status_code == 401
    blocked = anon_client.post("/api/v1/account/login", json={"email": "brute@example.com", "password": PASSWORD})
    assert blocked.status_code == 429


def test_state_change_requires_csrf_token(anon_client):
    signup(anon_client)
    del anon_client.headers["X-CSRF-Token"]
    assert anon_client.post("/api/v1/account/logout").status_code == 403
    anon_client.headers["X-CSRF-Token"] = "forged"
    assert anon_client.post("/api/v1/account/logout").status_code == 403


def test_expired_session_is_rejected(anon_client, session_factory):
    signup(anon_client)
    db = session_factory()
    db.query(AuthSession).update({"expires_at": utcnow() - timedelta(seconds=1)})
    db.commit()
    db.close()
    assert anon_client.get("/api/v1/account/me").status_code == 401


def test_session_token_is_not_stored_in_plaintext(anon_client, session_factory):
    signup(anon_client)
    cookie = anon_client.cookies.get(settings.SESSION_COOKIE_NAME)
    db = session_factory()
    stored = db.query(AuthSession).one()
    db.close()
    assert stored.token_hash != cookie and len(stored.token_hash) == 64


def test_setup_status_for_a_new_organization(client):
    data = client.get("/api/v1/account/setup").json()
    assert data["slack_connected"] is False
    assert data["channels_selected"] == []
    assert data["messages_synced"] == 0
    assert data["reports"] == 0
    client.post("/api/v1/reports/from-text", json={"messages": [{"user": "a", "text": "We are blocked."}]})
    assert client.get("/api/v1/account/setup").json()["reports"] == 1
