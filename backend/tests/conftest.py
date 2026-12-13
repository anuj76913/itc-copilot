from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.models  # noqa: F401  (register tables)
from app.common.gstin import build_gstin
from app.db import Base, get_engine, get_session_factory
from app.settings import get_settings

TODAY = date(2026, 12, 12)
BUYER = build_gstin("27", "ZZZCB0001B")
REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN = REPO_ROOT / "samples" / "golden"


@pytest.fixture(autouse=True)
def _test_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Each test gets a fresh SQLite file, upload folder and clean cached settings."""
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    # Never call Groq from tests: the real key may be in .env, so override it here.
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("AI_ENABLED", "false")
    monkeypatch.setattr("app.services.imports._today", lambda: TODAY)
    for cached in (get_settings, get_engine, get_session_factory):
        cached.cache_clear()
    yield
    for cached in (get_settings, get_engine, get_session_factory):
        cached.cache_clear()


@pytest.fixture
def client() -> TestClient:
    from app.main import create_app

    Base.metadata.create_all(get_engine())
    return TestClient(create_app())


@pytest.fixture
def new_run(client: TestClient) -> Callable[..., dict[str, Any]]:
    def make(period: str = "2026-11", buyer: str = BUYER) -> dict[str, Any]:
        response = client.post("/api/runs", json={"return_period": period, "buyer_gstin": buyer})
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    return make


@pytest.fixture
def upload(client: TestClient) -> Callable[..., Any]:
    def send(run_id: int, name: str, data: bytes, kind: str = "PURCHASE_REGISTER") -> Any:
        return client.post(
            f"/api/runs/{run_id}/files", data={"kind": kind}, files={"file": (name, data)}
        )

    return send
