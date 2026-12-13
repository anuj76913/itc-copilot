"""Decisions (arch 6.7; DEC-01 to DEC-12) and their persistence across re-imports (DEC-10)."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import BUYER

S1 = "27ZZZCA0001A1Z4"
S2 = "27ZZZCA0002A1Z3"
HEADER = "Supplier GSTIN,Supplier Name,Invoice No,Invoice Date,Taxable Value,IGST,CGST,SGST\n"
NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]


def books(rows: list[tuple[str, str, str]]) -> bytes:
    lines = "".join(
        f"{g},Alpha Steel,{n},04-11-2026,{t},0,{float(t) * 0.09:.2f},{float(t) * 0.09:.2f}\n"
        for g, n, t in rows
    )
    return (HEADER + lines).encode()


def portal(rows: list[tuple[str, str, str]]) -> bytes:
    groups: dict[str, list[dict[str, Any]]] = {}
    for gstin, number, taxable in rows:
        t = float(taxable)
        groups.setdefault(gstin, []).append(
            {"inum": number, "dt": "04-11-2026",
             "items": [{"txval": t, "cgst": round(t * 0.09, 2), "sgst": round(t * 0.09, 2)}]}
        )  # fmt: skip
    b2b = [{"ctin": g, "trdnm": "Alpha Steel", "inv": d} for g, d in groups.items()]
    return json.dumps(
        {"data": {"gstin": BUYER, "rtnprd": "112026", "docdata": {"b2b": b2b}}}
    ).encode()


BOOKS = [
    (S1, "INV-1", "1000"),
    (S1, "INV-2", "2000"),
    (S1, "INV/3/26-27", "500"),
    (S1, "INV/6/26-27", "400"),
    (S1, "INV-4", "800"),
    (S1, "INV-5", "300"),
    (S2, "B-9", "100"),
]
PORTAL = [
    (S1, "INV-1", "1000"),
    (S1, "INV-2", "1500"),
    (S1, "3", "500"),
    (S1, "6", "400"),
    (S1, "INV-4", "800"),
    (S1, "INV-5", "300"),
]


@pytest.fixture
def run_id(client: TestClient, new_run: NewRun, upload: Upload) -> int:
    run = new_run()
    upload(run["id"], "books.csv", books(BOOKS))
    upload(run["id"], "gstr2b.json", portal(PORTAL), kind="GSTR2B")
    assert client.post(f"/api/runs/{run['id']}/match").status_code == 200
    return int(run["id"])


def rows_by_type(client: TestClient, run_id: int) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for row in client.get(f"/api/runs/{run_id}/rows?page_size=500").json()["items"]:
        out.setdefault(row["type"], []).append(row)
    return out


def decide(
    client: TestClient, run_id: int, rows: list[dict[str, Any]], action: str, **extra: Any
) -> Any:
    body = {
        "row_ids": [r["id"] for r in rows],
        "action": action,
        "row_versions": {str(r["id"]): r["row_version"] for r in rows},
        **extra,
    }
    return client.post(f"/api/runs/{run_id}/decisions", json=body)


def code(response: Any) -> str:
    return response.json()["error"]["code"]  # type: ignore[no-any-return]


def test_rows_carry_template_suggestions(client: TestClient, run_id: int) -> None:
    rows = rows_by_type(client, run_id)
    amount = rows["AMOUNT_DIFF_BIG"][0]["suggestion"]
    assert amount["source"] == "TEMPLATE"
    assert amount["confidence_display"] == "RULE_BASED"
    assert "Rs 2,000.00" in amount["explanation"] and "Rs 1,500.00" in amount["explanation"]
    assert amount["supplier_action_needed"].startswith("Amend invoice INV-2")
    assert rows["MISSING_ON_PORTAL"][0]["suggestion"]["reason"].startswith("Do not claim it")


def test_follow_suggestion_needs_no_note(client: TestClient, run_id: int) -> None:
    row = rows_by_type(client, run_id)["AMOUNT_DIFF_BIG"][0]
    body = decide(client, run_id, [row], "PENDING").json()
    decided = body["rows"][0]
    assert decided["decision"]["action"] == "PENDING"
    assert decided["decision"]["followed_suggestion"] is True
    assert decided["decision"]["decided_by"] == "Local user"
    assert decided["row_version"] == row["row_version"] + 1
    assert body["summary"]["decided"] == 1


def test_going_against_suggestion_needs_a_note(client: TestClient, run_id: int) -> None:  # DEC-03
    row = rows_by_type(client, run_id)["AMOUNT_DIFF_BIG"][0]
    response = decide(client, run_id, [row], "ACCEPT")
    assert code(response) == "NOTE_REQUIRED"
    body = decide(client, run_id, [row], "ACCEPT", note="Supplier confirmed by phone").json()
    assert body["rows"][0]["decision"]["followed_suggestion"] is False
    assert body["rows"][0]["decision"]["note"] == "Supplier confirmed by phone"


def test_impossible_actions_are_blocked(client: TestClient, run_id: int) -> None:  # DEC-04
    row = rows_by_type(client, run_id)["MISSING_ON_PORTAL"][0]
    response = decide(client, run_id, [row], "ACCEPT", note="try")
    assert code(response) == "ACTION_NOT_ALLOWED"
    assert "not on the portal" in response.json()["error"]["message"]
    assert decide(client, run_id, [row], "DEFER").status_code == 200


def test_bulk_only_for_green(client: TestClient, run_id: int) -> None:  # DEC-02
    rows = rows_by_type(client, run_id)
    mixed = rows["MATCHED"] + rows["AMOUNT_DIFF_BIG"]
    response = decide(client, run_id, mixed, "ACCEPT")
    assert code(response) == "BULK_NOT_ALLOWED"
    assert response.json()["error"]["details"]["rows"] == [rows["AMOUNT_DIFF_BIG"][0]["id"]]
    assert all(
        r["decision"] is None for r in rows_by_type(client, run_id)["MATCHED"]
    )  # nothing saved
    assert decide(client, run_id, rows["MATCHED"], "ACCEPT").status_code == 200


def test_supplier_pattern_accept(client: TestClient, run_id: int) -> None:  # DEC-11
    rows = rows_by_type(client, run_id)
    fmt = rows["INVOICE_NO_FORMAT"]
    assert decide(client, run_id, fmt, "ACCEPT", pattern_confirmed=True).status_code == 200
    green = rows["MATCHED"][:2]
    assert (
        code(decide(client, run_id, green, "ACCEPT", pattern_confirmed=True)) == "PATTERN_INVALID"
    )


def test_version_conflict(client: TestClient, run_id: int) -> None:  # DEC-05
    row = rows_by_type(client, run_id)["AMOUNT_DIFF_BIG"][0]
    assert decide(client, run_id, [row], "PENDING").status_code == 200
    stale = decide(client, run_id, [row], "REJECT", note="late")  # still the old version
    assert stale.status_code == 409
    assert code(stale) == "ROW_CHANGED"
    assert stale.json()["error"]["details"]["rows"][0]["decided_by"] == "Local user"


def test_accept_all_green_and_undo(client: TestClient, run_id: int) -> None:  # DEC-01, DEC-06
    url = f"/api/runs/{run_id}/decisions"
    summary = client.get(f"/api/runs/{run_id}/summary").json()
    assert summary["green_to_accept"] == 3
    wrong = client.post(f"{url}/accept-all-green", json={"expected_count": 2})
    assert code(wrong) == "GREEN_CHANGED"
    body = client.post(f"{url}/accept-all-green", json={"expected_count": 3}).json()
    assert body["count"] == 3
    assert body["summary"]["green_to_accept"] == 0
    assert code(client.post(f"{url}/accept-all-green", json={})) == "NOTHING_TO_ACCEPT"

    undone = client.post(f"{url}/undo").json()
    assert undone["count"] == 3
    assert all(r["decision"] is None for r in rows_by_type(client, run_id)["MATCHED"])
    assert undone["summary"]["green_to_accept"] == 3
    assert code(client.post(f"{url}/undo")) == "NOTHING_TO_UNDO"


def test_accept_all_green_keeps_deliberate_decisions(client: TestClient, run_id: int) -> None:
    green = rows_by_type(client, run_id)["MATCHED"][0]
    decide(client, run_id, [green], "PENDING", note="checking with stores")
    body = client.post(f"/api/runs/{run_id}/decisions/accept-all-green", json={}).json()
    assert body["count"] == 2
    row = next(r for r in rows_by_type(client, run_id)["MATCHED"] if r["id"] == green["id"])
    assert row["decision"]["action"] == "PENDING"


def test_undo_restores_earlier_decision(client: TestClient, run_id: int) -> None:
    first, second = rows_by_type(client, run_id)["INVOICE_NO_FORMAT"]
    decide(client, run_id, [first], "PENDING", note="checking with stores")
    first = next(
        r for r in rows_by_type(client, run_id)["INVOICE_NO_FORMAT"] if r["id"] == first["id"]
    )
    assert (
        decide(client, run_id, [first, second], "ACCEPT", pattern_confirmed=True).status_code == 200
    )
    client.post(f"/api/runs/{run_id}/decisions/undo")
    rows = {r["id"]: r for r in rows_by_type(client, run_id)["INVOICE_NO_FORMAT"]}
    assert rows[first["id"]]["decision"]["action"] == "PENDING"
    assert rows[first["id"]]["decision"]["note"] == "checking with stores"
    assert rows[second["id"]]["decision"] is None
    detail = client.get(f"/api/runs/{run_id}/rows/{first['id']}").json()
    assert [d["action"] for d in detail["decision_history"] if d] == [
        "PENDING",
        "ACCEPT",
        "PENDING",
    ]


def test_decisions_need_a_matched_run(client: TestClient, new_run: NewRun) -> None:
    run = new_run()
    body = {"row_ids": [1], "action": "ACCEPT", "row_versions": {"1": 1}}
    assert code(client.post(f"/api/runs/{run['id']}/decisions", json=body)) == "NOT_MATCHED"


def test_needs_action_and_review_again_filters(client: TestClient, run_id: int) -> None:
    url = f"/api/runs/{run_id}/rows"
    open_rows = client.get(url, params={"needs_action": True}).json()
    assert open_rows["total"] == 4  # amount diff, two format-only, missing on portal
    decide(client, run_id, rows_by_type(client, run_id)["AMOUNT_DIFF_BIG"], "PENDING")
    assert client.get(url, params={"needs_action": True}).json()["total"] == 3
    assert client.get(url, params={"needs_review": True}).json()["total"] == 0


def test_decisions_survive_reimport_and_changed_rows_need_review(
    client: TestClient, run_id: int, upload: Upload
) -> None:  # DEC-10, IMS-04
    rows = rows_by_type(client, run_id)
    decide(client, run_id, rows["MATCHED"], "ACCEPT")
    decide(client, run_id, rows["AMOUNT_DIFF_BIG"], "PENDING")
    report = client.get(f"/api/runs/{run_id}/import-report").json()
    portal_file = next(f for f in report["files"] if f["kind"] == "GSTR2B")
    # Supplier corrected INV-2 (now matches) and the books are unchanged otherwise.
    fixed = [(g, n, "2000" if n == "INV-2" else t) for g, n, t in PORTAL]
    response = client.put(
        f"/api/runs/{run_id}/files/{portal_file['id']}",
        files={"file": ("gstr2b-v2.json", portal(fixed))},
    )
    assert response.status_code == 200, response.text
    client.post(f"/api/runs/{run_id}/match")

    after = rows_by_type(client, run_id)
    by_number = {
        r["books"][0]["invoice_no_raw"]: r for t in after.values() for r in t if r["books"]
    }
    assert by_number["INV-1"]["decision"]["action"] == "ACCEPT"
    assert by_number["INV-1"]["needs_review"] is False
    assert by_number["INV-1"]["decision"]["kind"] == "CARRIED"
    changed = by_number["INV-2"]
    assert changed["type"] == "MATCHED"
    assert changed["needs_review"] is True  # facts changed: review again
    assert changed["decision"]["action"] == "PENDING"  # earlier decision kept
    summary = client.get(f"/api/runs/{run_id}/summary").json()
    assert summary["review_again"] == 1
    assert (
        client.get(f"/api/runs/{run_id}/rows", params={"needs_review": True}).json()["total"] == 1
    )
