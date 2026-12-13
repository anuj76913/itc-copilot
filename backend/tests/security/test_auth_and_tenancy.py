"""Sign-in, roles, CSRF header and tenant isolation (SEC-04; Phase 6)."""

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import Base, get_engine, get_session_factory
from app.main import check_settings, create_app
from app.models import Organisation, User
from app.services.auth import CSRF_HEADER, hash_password, throttle, verify_password
from app.settings import Settings, get_settings
from tests.conftest import BUYER

PASSWORD = "correct horse battery"  # noqa: S105 - test-only, never a real account
S1 = "27ZZZCA0001A1Z4"


@pytest.fixture
def auth_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str, str, str], None]]:
    monkeypatch.setenv("AUTH_ENABLED", "true")
    get_settings.cache_clear()
    throttle._failures.clear()
    Base.metadata.create_all(get_engine())

    def add_user(org_name: str, email: str, role: str = "USER") -> None:
        with get_session_factory()() as session:
            org = session.query(Organisation).filter_by(name=org_name).first()
            if org is None:
                org = Organisation(name=org_name, buyer_gstins=[], settings={})
                session.add(org)
                session.flush()
            session.add(
                User(org_id=org.id, name=email.split("@")[0], email=email, role=role,
                     password_hash=hash_password(PASSWORD))
            )  # fmt: skip
            session.commit()

    yield add_user
    get_settings.cache_clear()
    throttle._failures.clear()


def signed_in(email: str) -> TestClient:
    client = TestClient(create_app())
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    client.headers[CSRF_HEADER] = "1"
    return client


def test_passwords_are_salted_scrypt_hashes() -> None:
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second and first.startswith("scrypt$") and PASSWORD not in first
    assert verify_password(PASSWORD, first) and not verify_password("wrong password!", first)
    assert not verify_password(PASSWORD, None) and not verify_password(PASSWORD, "bad$hash")
    with pytest.raises(ValueError):
        hash_password("short")


def test_shared_environments_refuse_to_start_without_sign_in() -> None:
    with pytest.raises(RuntimeError):
        check_settings(Settings(app_env="production", auth_enabled=False))
    check_settings(Settings(app_env="production"))  # on by default there
    assert Settings(app_env="production").secure_cookies is True
    assert Settings(app_env="local").auth_required is False


def test_sign_in_flow(auth_on: Callable[..., None]) -> None:
    auth_on("Org A", "priya@a.example")
    client = TestClient(create_app())
    assert client.get("/api/runs").status_code == 401
    assert client.get("/api/health").status_code == 200  # public
    wrong = client.post("/api/auth/login", json={"email": "priya@a.example", "password": "nope"})
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "SIGN_IN_FAILED"
    unknown = client.post("/api/auth/login", json={"email": "who@a.example", "password": "x"})
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]

    ok = client.post("/api/auth/login", json={"email": "Priya@A.example", "password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["organisation"] == "Org A"
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    assert client.get("/api/auth/me").json()["email"] == "priya@a.example"

    body = {"return_period": "2026-11", "buyer_gstin": BUYER}
    no_header = client.post("/api/runs", json=body)
    assert (
        no_header.status_code == 403 and no_header.json()["error"]["code"] == "CSRF_HEADER_MISSING"
    )
    assert client.post("/api/runs", json=body, headers={CSRF_HEADER: "1"}).status_code == 201

    assert client.post("/api/auth/logout", headers={CSRF_HEADER: "1"}).status_code == 204
    assert client.get("/api/runs").status_code == 401


def test_repeated_failures_are_throttled(auth_on: Callable[..., None]) -> None:
    auth_on("Org A", "priya@a.example")
    client = TestClient(create_app())
    for _ in range(5):
        client.post("/api/auth/login", json={"email": "priya@a.example", "password": "nope"})
    blocked = client.post(
        "/api/auth/login", json={"email": "priya@a.example", "password": PASSWORD}
    )
    assert blocked.status_code == 429


def test_security_headers(auth_on: Callable[..., None]) -> None:
    response = TestClient(create_app()).get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def _org_a_data(client: TestClient) -> dict[str, int]:
    """A matched run with a decision, a reminder and an AI-free suggestion, in org A."""
    run = client.post("/api/runs", json={"return_period": "2026-11", "buyer_gstin": BUYER}).json()
    books = (
        "Supplier GSTIN,Supplier Name,Invoice No,Invoice Date,Taxable Value,IGST,CGST,SGST\n"
        f"{S1},Alpha,INV-1,04-11-2026,1000,0,90,90\n{S1},Alpha,INV-2,04-11-2026,500,0,45,45\n"
    ).encode()
    portal = {"data": {"gstin": BUYER, "rtnprd": "112026", "docdata": {"b2b": [{"ctin": S1,
              "inv": [{"inum": "INV-1", "dt": "04-11-2026",
                       "items": [{"txval": 900, "cgst": 81, "sgst": 81}]}]}]}}}  # fmt: skip
    file_id = client.post(f"/api/runs/{run['id']}/files", data={"kind": "PURCHASE_REGISTER"},
                          files={"file": ("b.csv", books)}).json()["id"]  # fmt: skip
    client.post(f"/api/runs/{run['id']}/files", data={"kind": "GSTR2B"},
                files={"file": ("p.json", json.dumps(portal).encode())})  # fmt: skip
    client.post(f"/api/runs/{run['id']}/match")
    rows = client.get(f"/api/runs/{run['id']}/rows").json()["items"]
    row = next(r for r in rows if r["portal"])
    message = client.post(f"/api/runs/{run['id']}/supplier-messages", json={"supplier_gstin": S1})
    token = client.post("/api/import-tokens", json={"name": "Org A agent"}).json()
    return {
        "token": token["id"],
        "run": run["id"],
        "file": file_id,
        "row": row["id"],
        "suggestion": row["suggestion"]["id"],
        "message": message.json()["id"],
    }


def test_other_organisations_data_is_invisible(auth_on: Callable[..., None]) -> None:
    auth_on("Org A", "a@a.example", "ADMIN")
    auth_on("Org B", "b@b.example", "ADMIN")
    ids = _org_a_data(signed_in("a@a.example"))
    other = signed_in("b@b.example")
    run, row = ids["run"], ids["row"]
    gets = [
        f"/api/runs/{run}",
        f"/api/runs/{run}/import-report",
        f"/api/runs/{run}/invoices",
        f"/api/runs/{run}/match",
        f"/api/runs/{run}/rows",
        f"/api/runs/{run}/rows/{row}",
        f"/api/runs/{run}/rows/{row}/pair-candidates",
        f"/api/runs/{run}/summary",
        f"/api/runs/{run}/ai",
        f"/api/runs/{run}/supplier-messages",
        f"/api/supplier-messages/{ids['message']}",
        f"/api/supplier-messages/{ids['message']}/invoices.xlsx",
        f"/api/runs/{run}/lock",
        f"/api/runs/{run}/open-items",
        f"/api/runs/{run}/reusable-decisions",
        f"/api/runs/{run}/audit",
        f"/api/runs/{run}/export",
    ]
    for path in gets:
        assert other.get(path).status_code == 404, path
    writes: list[tuple[str, str, Any]] = [
        ("POST", f"/api/runs/{run}/match", None),
        ("POST", f"/api/runs/{run}/decisions",
         {"row_ids": [row], "action": "PENDING", "row_versions": {str(row): 1}}),
        ("POST", f"/api/runs/{run}/rows/{row}/unpair", None),
        ("POST", f"/api/runs/{run}/supplier-messages", {"supplier_gstin": S1}),
        ("PATCH", f"/api/supplier-messages/{ids['message']}", {"status": "RESOLVED"}),
        ("POST", f"/api/suggestions/{ids['suggestion']}/feedback", {"verdict": "NOT_HELPFUL"}),
        ("POST", f"/api/runs/{run}/lock", {"allow_undecided": True}),
        ("POST", f"/api/runs/{run}/unlock", {"reason": "Trying another org's month"}),
        ("POST", f"/api/runs/{run}/reuse-decisions", None),
        ("PUT", f"/api/runs/{run}/files/{ids['file']}", "file"),
        ("DELETE", f"/api/import-tokens/{ids['token']}", None),
    ]  # fmt: skip
    for method, path, body in writes:
        if body == "file":
            response = other.request(method, path, files={"file": ("x.csv", b"a,b\n1,2\n")})
        else:
            response = other.request(method, path, json=body)
        assert response.status_code == 404, (method, path, response.text)
    assert other.get("/api/runs").json() == []
    assert other.get("/api/import-tokens").json() == []
    assert other.get(f"/api/suppliers/{S1}").json()["previous_reminders"] == []


def test_only_admins_unlock(auth_on: Callable[..., None]) -> None:
    auth_on("Org A", "admin@a.example", "ADMIN")
    auth_on("Org A", "user@a.example", "USER")
    admin = signed_in("admin@a.example")
    run = _org_a_data(admin)["run"]
    admin.post(f"/api/runs/{run}/continue")  # small sample: acknowledge the unmatched warning
    assert admin.post(f"/api/runs/{run}/lock", json={"allow_undecided": True}).status_code == 200
    user = signed_in("user@a.example")
    denied = user.post(f"/api/runs/{run}/unlock", json={"reason": "I would like to change it"})
    assert denied.status_code == 403
    ok = admin.post(f"/api/runs/{run}/unlock", json={"reason": "Correction from supplier"})
    assert ok.status_code == 200
