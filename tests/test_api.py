from fastapi.testclient import TestClient
from unittest.mock import patch

from app.main import app

client = TestClient(app)


def test_root_opens_the_app():
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/ui/"


def test_ui_and_assets_are_served_with_security_headers():
    page = client.get("/ui/")
    assert page.status_code == 200 and "app.js" in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY"
    assert client.get("/ui/assets/app.js").status_code == 200
    assert client.get("/ui/assets/app.css").status_code == 200


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "ok"


@patch("app.main.check_db_connection")
def test_health_db_failure(mock_check):
    mock_check.return_value = False
    response = client.get("/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "unhealthy"
    assert data["database"] == "error"
    assert "credentials" not in str(data).lower()
    assert "exception" not in str(data).lower()
