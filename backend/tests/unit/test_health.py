import pytest
from fastapi.testclient import TestClient

from app.db import get_engine


def test_health_ok(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["environment"] == "test"
    assert body["ai_enabled"] is False


def test_health_reports_unreachable_database(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.health.database_is_reachable", lambda: False)
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["database"] == "unreachable"


def test_unknown_route_uses_error_shape(client: TestClient) -> None:
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "details": None}
    }


def test_engine_uses_test_database() -> None:
    assert str(get_engine().url).startswith("sqlite:///")
