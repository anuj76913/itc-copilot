"""Automatic import from Tally / SAP exports (Phase 8): tokens, the endpoint and the agent."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import BUYER, GOLDEN, REPO_ROOT

FOLDER = GOLDEN / "01-core-matching"


def _load_agent() -> ModuleType:
    spec = importlib.util.spec_from_file_location("itc_agent", REPO_ROOT / "agent" / "itc_agent.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["itc_agent"] = module
    spec.loader.exec_module(module)
    return module


agent = _load_agent()


@pytest.fixture
def token(client: TestClient) -> str:
    response = client.post("/api/import-tokens", json={"name": "Office PC"})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["token"].startswith("itc_") and body["prefix"] == body["token"][:12]
    return str(body["token"])


def post(client: TestClient, token: str, name: str, data: bytes, **form: Any) -> Any:
    return client.post(
        "/api/auto-import",
        headers={"Authorization": f"Bearer {token}"},
        data={k: str(v).lower() if isinstance(v, bool) else v for k, v in form.items()},
        files={"file": (name, data)},
    )


def test_tokens_are_required_and_only_work_here(client: TestClient, token: str) -> None:
    data = (FOLDER / "gstr2b.json").read_bytes()
    assert client.post("/api/auto-import", files={"file": ("g.json", data)}).status_code == 401
    bad = post(client, "itc_not-a-real-token", "g.json", data)
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "TOKEN_INVALID"
    ping = client.get("/api/auto-import/ping", headers={"Authorization": f"Bearer {token}"})
    assert ping.json()["token"] == "Office PC"
    listed = client.get("/api/import-tokens").json()
    assert len(listed) == 1 and "token" not in listed[0] and listed[0]["last_used_at"]

    client.delete(f"/api/import-tokens/{listed[0]['id']}")
    revoked = post(client, token, "g.json", data)
    assert revoked.status_code == 401
    assert client.get("/api/import-tokens").json()[0]["revoked_at"]


def test_files_find_their_month_and_match(client: TestClient, token: str) -> None:
    books = (FOLDER / "purchase_register_tally.xml").read_bytes()
    missing = post(client, token, "tally.xml", books)
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "MONTH_REQUIRED"

    first = post(client, token, "tally.xml", books, buyer_gstin=BUYER, period="2026-11", match=True)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["run_created"] and body["result"] == "ADDED" and body["kind"] == "PURCHASE_REGISTER"
    assert body["invoices"] > 30 and not body["needs_mapping"]
    assert body["match_status"] == "IMPORTED" and "GSTR-2B" in body["match_message"]

    portal = post(client, token, "gstr2b.json", (FOLDER / "gstr2b.json").read_bytes(), match=True)
    result = portal.json()
    assert result["run_id"] == body["run_id"] and result["period"] == "2026-11"
    assert result["kind"] == "GSTR2B" and result["match_status"] == "MATCHED"
    again = post(client, token, "gstr2b.json", (FOLDER / "gstr2b.json").read_bytes(), match=True)
    assert again.json()["result"] == "UNCHANGED"
    assert again.json()["match_message"] == "Nothing changed; matching was not run again."
    matched = client.get(f"/api/runs/{body['run_id']}/audit?event_type=RUN_MATCHED").json()
    assert len(matched) == 1

    events = client.get(f"/api/runs/{body['run_id']}/audit?event_type=AUTO_IMPORT").json()
    assert {e["payload"]["result"] for e in events} == {"ADDED", "UNCHANGED"}
    assert all(e["payload"]["token_name"] == "Office PC" for e in events)


def test_changed_export_replaces_and_locked_month_is_refused(
    client: TestClient, token: str
) -> None:
    csv = (FOLDER / "purchase_register.csv").read_bytes()
    first = post(client, token, "p.csv", csv, buyer_gstin=BUYER, period="2026-11").json()
    changed = (
        csv + b"27ZZZCA0001A1Z4,Alpha Steel Works,EXTRA-1,30-11-2026,Invoice,100,0,9,9,0,118\n"
    )
    second = post(client, token, "p.csv", changed, buyer_gstin=BUYER, period="2026-11").json()
    assert second["result"] == "REPLACED" and second["invoices"] == first["invoices"] + 1
    # One Purchase Register per month: a differently named export replaces it too.
    other = post(client, token, "p2.csv", csv[:200] + b"\n", buyer_gstin=BUYER, period="2026-11")
    assert other.json()["result"] == "REPLACED"
    report = client.get(f"/api/runs/{first['run_id']}/import-report").json()
    assert [f["original_name"] for f in report["files"]] == ["p2.csv"]

    run_id = first["run_id"]
    client.post(
        f"/api/runs/{run_id}/files",
        data={"kind": "GSTR2B"},
        files={"file": ("g.json", (FOLDER / "gstr2b.json").read_bytes())},
    )
    client.post(f"/api/runs/{run_id}/match")
    client.post(f"/api/runs/{run_id}/continue")
    assert (
        client.post(f"/api/runs/{run_id}/lock", json={"allow_undecided": True}).status_code == 200
    )
    locked = post(client, token, "p.csv", csv, buyer_gstin=BUYER, period="2026-11")
    assert locked.status_code == 409 and locked.json()["error"]["code"] == "PERIOD_LOCKED"


def test_unmapped_register_waits_for_a_person(client: TestClient, token: str) -> None:
    odd = b"Vendor Code,Bill Ref,Amount\nV1,B-1,100\n"
    body = post(client, token, "odd.csv", odd, buyer_gstin=BUYER, period="2026-11").json()
    assert body["needs_mapping"] and body["invoices"] is None


# --- The pickup agent (agent/itc_agent.py), talking to the app in-process ------------------


@pytest.fixture
def agent_client(client: TestClient, token: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    def request(
        self: Any,
        method: str,
        path: str,
        body: bytes | None = None,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token}"}
        if content_type:
            headers["Content-Type"] = content_type
        response = client.request(method, path, content=body, headers=headers)
        if response.status_code >= 400:
            error = response.json()["error"]
            raise agent.AgentError(f"{response.status_code} {error['code']}: {error['message']}")
        return response.json()  # type: ignore[no-any-return]

    monkeypatch.setattr(agent.Client, "_request", request)
    return agent.Client("http://localhost:8000", token)


def test_agent_refuses_unsafe_settings() -> None:
    with pytest.raises(agent.AgentError, match="plain http"):
        agent.Client("http://itc.example.com", "itc_x")
    agent.Client("http://localhost:8000", "itc_x")
    agent.Client("https://itc.example.com", "itc_x")
    with pytest.raises(agent.AgentError, match="import token"):
        agent.Client("https://itc.example.com", "")


def test_period_from_file_names() -> None:
    assert agent.period_from_name("purchases_2026-11.xlsx") == "2026-11"
    assert agent.period_from_name("PR 11-2026.csv") == "2026-11"
    assert agent.period_from_name("Daybook202610.xml") == "2026-10"
    assert agent.period_from_name("purchases.xlsx") is None


def test_agent_watch_sends_new_and_changed_files_once(
    agent_client: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "exports"
    folder.mkdir()
    (folder / "purchases_2026-11.xml").write_bytes(
        (FOLDER / "purchase_register_tally.xml").read_bytes()
    )
    (folder / "gstr2b.json").write_bytes((FOLDER / "gstr2b.json").read_bytes())
    (folder / "notes.txt").write_text("ignored")
    assert agent.watch(agent_client, folder, BUYER, None, True, True, 1) == 0
    out = capsys.readouterr().out
    assert "PURCHASE_REGISTER 2026-11 v1: added" in out and "matched" in out
    state = json.loads((folder / agent.STATE_FILE).read_text())
    assert set(state) == {"purchases_2026-11.xml", "gstr2b.json"}

    assert agent.watch(agent_client, folder, BUYER, None, True, True, 1) == 0
    assert capsys.readouterr().out == ""  # nothing new

    (folder / "unknown.csv").write_text("a,b\n1,2\n")
    assert agent.watch(agent_client, folder, BUYER, None, False, True, 1) == 1
    assert "give --gstin and --period" in capsys.readouterr().err


def test_tally_request_asks_for_the_whole_month() -> None:
    xml = agent.tally_request("2026-02", "Acme & Co").decode()
    assert "<SVFROMDATE>20260201</SVFROMDATE>" in xml and "<SVTODATE>20260228</SVTODATE>" in xml
    assert "<SVCURRENTCOMPANY>Acme &amp; Co</SVCURRENTCOMPANY>" in xml


def test_agent_command_line_never_prints_the_token(
    agent_client: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    token: str,
) -> None:
    monkeypatch.setenv("ITC_URL", "http://localhost:8000")
    monkeypatch.setenv("ITC_TOKEN", token)
    assert agent.main(["ping"]) == 0
    path = FOLDER / "gstr2b.json"
    assert agent.main(["upload", str(path)]) == 0
    output = capsys.readouterr()
    assert "Connected to" in output.out and "GSTR2B 2026-11" in output.out
    assert token not in output.out + output.err
    monkeypatch.setenv("ITC_TOKEN", "")
    assert agent.main(["ping"]) == 2
