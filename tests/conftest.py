import itertools
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  (registers models on Base.metadata)
from app.core.config import settings
from app.db.session import Base, get_db
from app.main import app

PASSWORD = "correct horse battery"
_counter = itertools.count(1)


@pytest.fixture(autouse=True)
def _test_settings(monkeypatch):
    # TestClient talks plain http, where browsers (and httpx) drop Secure cookies.
    monkeypatch.setattr(settings, "SESSION_COOKIE_SECURE", False)
    monkeypatch.setattr(settings, "ALLOW_SIGNUP", True)


@pytest.fixture()
def session_factory(tmp_path):
    # Set TEST_DATABASE_URL (e.g. a throwaway Postgres) to run the suite against it.
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        engine = create_engine(url)
        Base.metadata.drop_all(bind=engine)
    else:
        engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.fixture()
def anon_client(session_factory):
    with TestClient(app) as client:
        yield client


def signup(client: TestClient, email: str | None = None, org: str = "Acme") -> dict:
    email = email or f"user{next(_counter)}@example.com"
    response = client.post(
        "/api/v1/account/signup",
        json={"email": email, "password": PASSWORD, "name": "Test User", "organization_name": org},
    )
    assert response.status_code == 201, response.text
    data = response.json()
    client.headers["X-CSRF-Token"] = data["csrf_token"]
    return data


@pytest.fixture()
def client(session_factory):
    """A signed-in client (with its CSRF header set) for an organization called Acme."""
    with TestClient(app) as test_client:
        signup(test_client)
        yield test_client


@pytest.fixture()
def make_client(session_factory):
    """Factory for extra signed-in clients, each in its own organization."""
    clients = []

    def _make(org: str = "Other Co") -> TestClient:
        c = TestClient(app)
        c.__enter__()
        clients.append(c)
        signup(c, org=org)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)
