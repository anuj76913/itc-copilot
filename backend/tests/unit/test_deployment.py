"""Render deployment support (docs/deployment-plan.md): pages served by the API server, the
database URL from the host, the first admin from environment variables, missing uploads."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import Base, get_engine
from app.frontend import IMMUTABLE, PAGE_CSP
from app.settings import Settings, get_settings
from scripts import bootstrap_admin
from tests.conftest import BUYER

NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgresql://u:p@host:5432/itc", "postgresql+psycopg://u:p@host:5432/itc"),
        ("postgres://u:p@host/itc", "postgresql+psycopg://u:p@host/itc"),
        ("postgresql+psycopg://u:p@h/itc", "postgresql+psycopg://u:p@h/itc"),
        ("sqlite:///./local.db", "sqlite:///./local.db"),
    ],
)
def test_host_database_urls_use_the_psycopg_driver(given: str, expected: str) -> None:
    assert Settings(_env_file=None, database_url=given).database_url == expected  # type: ignore[call-arg]


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ITC Copilot</title>")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("outside")
    monkeypatch.setenv("FRONTEND_DIST", str(dist))
    get_settings.cache_clear()
    from app.main import create_app

    Base.metadata.create_all(get_engine())
    return TestClient(create_app())


def test_pages_and_api_share_one_server(served: TestClient) -> None:
    for path in ("/", "/runs/1/reconciliation", "/insights"):
        page = served.get(path)
        assert page.status_code == 200 and "ITC Copilot" in page.text, path
        assert page.headers["content-security-policy"] == PAGE_CSP
        assert page.headers["cache-control"] == "no-cache"
    asset = served.get("/assets/index-abc123.js")
    assert asset.status_code == 200 and asset.headers["cache-control"] == IMMUTABLE
    assert served.get("/favicon.svg").text == "<svg/>"
    assert served.get("/api/health").json()["status"] == "ok"
    missing = served.get("/api/no-such-thing")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"
    assert "outside" not in served.get("/..%2Fsecret.txt").text
    assert served.get("/api/health").headers["cache-control"] == "no-store"


def test_public_demo_opens_without_sign_in_but_guards_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.main import check_settings, create_app

    demo = Settings(_env_file=None, app_env="demo")  # type: ignore[call-arg]
    assert not demo.auth_required and demo.secure_cookies and demo.samples_enabled
    with pytest.raises(RuntimeError, match="AI_ENABLED"):
        check_settings(Settings(_env_file=None, app_env="demo", ai_enabled=True))  # type: ignore[call-arg]
    with pytest.raises(RuntimeError, match="DEMO_SAMPLES"):
        check_settings(Settings(_env_file=None, app_env="demo", demo_samples=False))  # type: ignore[call-arg]

    monkeypatch.setenv("APP_ENV", "demo")
    get_settings.cache_clear()
    Base.metadata.create_all(get_engine())
    client = TestClient(create_app())
    me = client.get("/api/auth/me").json()
    assert me["auth_enabled"] is False and me["organisation"] == "Demo Traders"
    assert (
        client.post(
            "/api/auth/login", json={"email": "a@b.example", "password": "x" * 12}
        ).status_code
        == 409
    )
    loaded = client.post("/api/samples/core/load")
    assert loaded.status_code == 200, loaded.text
    assert client.get(f"/api/runs/{loaded.json()['open_run_id']}").json()["status"] == "MATCHED"
    assert "max-age" in client.get("/api/health").headers["strict-transport-security"]


def test_bootstrap_admin_creates_once_and_never_overwrites(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert bootstrap_admin.main() == 0  # nothing set: skipped
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "Owner@Example.com")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "short")
    assert bootstrap_admin.main() == 1
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "first password 123")
    assert bootstrap_admin.main() == 0
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "second password 456")
    assert bootstrap_admin.main() == 0  # exists: unchanged
    output = capsys.readouterr()
    assert "owner@example.com" not in (output.out + output.err).lower()
    assert "password 123" not in output.out + output.err

    monkeypatch.setenv("AUTH_ENABLED", "true")
    get_settings.cache_clear()
    from app.main import create_app

    app = TestClient(create_app())
    ok = app.post(
        "/api/auth/login", json={"email": "owner@example.com", "password": "first password 123"}
    )
    assert ok.status_code == 200 and ok.json()["role"] == "ADMIN"
    assert ok.json()["organisation"] == "Demo Traders"
    wrong = app.post(
        "/api/auth/login", json={"email": "owner@example.com", "password": "second password 456"}
    )
    assert wrong.status_code == 401
    get_settings.cache_clear()


def test_lost_upload_gives_a_clear_message(
    client: TestClient, new_run: NewRun, upload: Upload, tmp_path: Path
) -> None:
    run = new_run("2026-11", BUYER)
    body = b"Vendor,Bill Ref,Amount\nV1,B-1,100\n"
    file = upload(run["id"], "odd.csv", body).json()
    for stored in (tmp_path / "uploads").iterdir():  # what a restart on Render Free does
        stored.unlink()
    response = client.put(
        f"/api/runs/{run['id']}/column-mapping",
        json={"file_id": file["id"], "mapping": {"supplier_gstin": "Vendor"}},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "FILE_NOT_STORED"


def test_render_image_keeps_secrets_out_and_starts_correctly() -> None:
    from tests.conftest import REPO_ROOT

    ignored = (REPO_ROOT / ".dockerignore").read_text().split()
    assert ".env" in ignored and "**/*.db" in ignored and "**/uploads" in ignored
    dockerfile = (REPO_ROOT / "Dockerfile.render").read_text()
    assert "COPY backend/scripts ./scripts" in dockerfile and "COPY samples ./samples" in dockerfile
    start = dockerfile.split("CMD", 1)[1]
    assert start.index("alembic upgrade head") < start.index("scripts.bootstrap_admin")
    assert "${PORT:-10000}" in start and "--proxy-headers" in start
    assert 'FORWARDED_ALLOW_IPS="*"' in dockerfile
    blueprint = (REPO_ROOT / "render.yaml").read_text()
    assert "plan: free" in blueprint and "value: demo" in blueprint
    assert 'AI_ENABLED\n        value: "false"' in blueprint and "GROQ_API_KEY" not in blueprint
