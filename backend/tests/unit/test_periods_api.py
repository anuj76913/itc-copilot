"""Phase 6: lock / unlock, read-only months, carry-forward edges, run versions, claim
deadline, quarterly suppliers, audit trail and export (arch 6.10, 6.11; PER-*, DEC-07, SEC-02)."""

import io
import json
from collections.abc import Callable
from typing import Any

import openpyxl
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.db import get_session_factory
from app.models import User
from tests.conftest import BUYER, REPO_ROOT

APP = REPO_ROOT / "backend" / "app"

S1 = "27ZZZCA0001A1Z4"
S2 = "27ZZZCA0002A1Z3"
HEADER = "Supplier GSTIN,Supplier Name,Invoice No,Invoice Date,Taxable Value,IGST,CGST,SGST\n"
NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]
Rows = list[tuple[str, str, str, str]]  # gstin, number, date, taxable


def books(rows: Rows, name: str = "Alpha Steel") -> bytes:
    lines = "".join(
        f'{g},"{name}",{n},{d},{t},0,{float(t) * 0.09:.2f},{float(t) * 0.09:.2f}\n'
        for g, n, d, t in rows
    )
    return (HEADER + lines).encode()


def portal(rows: Rows, period: str) -> bytes:
    groups: dict[str, list[dict[str, Any]]] = {}
    for gstin, number, day, taxable in rows:
        t = float(taxable)
        groups.setdefault(gstin, []).append(
            {"inum": number, "dt": day,
             "items": [{"txval": t, "cgst": round(t * 0.09, 2), "sgst": round(t * 0.09, 2)}]}
        )  # fmt: skip
    b2b = [{"ctin": g, "trdnm": "Alpha Steel", "inv": d} for g, d in groups.items()]
    rtnprd = period[5:] + period[:4]
    return json.dumps(
        {"data": {"gstin": BUYER, "rtnprd": rtnprd, "docdata": {"b2b": b2b}}}
    ).encode()


OCT_BOOKS: Rows = [
    (S1, "A-1", "05-10-2026", "1000"),  # matched
    (S1, "A-2", "06-10-2026", "2000"),  # not on portal yet
    (S2, "B-1", "07-10-2026", "3000"),  # amount differs
]
OCT_PORTAL: Rows = [(S1, "A-1", "05-10-2026", "1000"), (S2, "B-1", "07-10-2026", "2500")]


def month(
    client: TestClient, new_run: NewRun, upload: Upload, period: str, b: Rows, p: Rows
) -> tuple[int, dict[str, Any]]:
    run = new_run(period)
    files = {
        "books": upload(run["id"], "books.csv", books(b)).json(),
        "portal": upload(run["id"], "gstr2b.json", portal(p, period), kind="GSTR2B").json(),
    }
    assert client.post(f"/api/runs/{run['id']}/match").status_code == 200
    return int(run["id"]), files


def rows(client: TestClient, run_id: int) -> dict[str, dict[str, Any]]:
    items = client.get(f"/api/runs/{run_id}/rows?page_size=500").json()["items"]
    return {(r["books"] or r["portal"])[0]["invoice_no_raw"]: r for r in items}


def decide(client: TestClient, run_id: int, row: dict[str, Any], action: str) -> Any:
    return client.post(
        f"/api/runs/{run_id}/decisions",
        json={
            "row_ids": [row["id"]],
            "action": action,
            "row_versions": {str(row["id"]): row["row_version"]},
            "note": None if action == row["rule_action"] else "Checked with the supplier",
        },
    )


def code(response: Any) -> str:
    return response.json()["error"]["code"]  # type: ignore[no-any-return]


# --- Lock and the read-only month (DEC-07) -------------------------------------------------


def test_lock_needs_decisions_or_explicit_consent(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run_id, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    preview = client.get(f"/api/runs/{run_id}/lock").json()
    assert preview["undecided"] == 2 and preview["to_carry_forward"] == 2
    refused = client.post(f"/api/runs/{run_id}/lock", json={})
    assert refused.status_code == 409 and code(refused) == "UNDECIDED_ROWS"
    locked = client.post(f"/api/runs/{run_id}/lock", json={"allow_undecided": True}).json()
    assert locked["run"]["status"] == "LOCKED" and locked["run"]["locked_at"]
    assert locked["carried_forward"] == 2
    assert code(client.post(f"/api/runs/{run_id}/lock", json={})) == "ALREADY_LOCKED"


def test_locked_month_rejects_every_change(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run_id, files = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    by_no = rows(client, run_id)
    assert (
        client.post(f"/api/runs/{run_id}/lock", json={"allow_undecided": True}).status_code == 200
    )
    attempts = [
        decide(client, run_id, by_no["A-1"], "ACCEPT"),
        client.post(f"/api/runs/{run_id}/decisions/accept-all-green", json={"expected_count": 1}),
        client.post(f"/api/runs/{run_id}/match"),
        upload(run_id, "more.csv", books([(S1, "Z-9", "01-10-2026", "10")])),
        client.put(
            f"/api/runs/{run_id}/files/{files['books']['id']}",
            files={"file": ("books.csv", books(OCT_BOOKS[:1]))},
        ),
        client.post(f"/api/runs/{run_id}/rows/{by_no['B-1']['id']}/unpair"),
        client.post(f"/api/runs/{run_id}/reuse-decisions"),
    ]
    for response in attempts:
        assert response.status_code == 409, response.text
        assert code(response) == "RUN_LOCKED"
    # Reading and exporting still work.
    assert client.get(f"/api/runs/{run_id}/rows").status_code == 200
    assert client.get(f"/api/runs/{run_id}/export").status_code == 200


def test_unlock_needs_admin_and_reason_and_marks_later_decisions(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run_id, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    client.post(f"/api/runs/{run_id}/lock", json={"allow_undecided": True})
    assert client.post(f"/api/runs/{run_id}/unlock", json={"reason": "short"}).status_code == 422

    with get_session_factory()() as session:  # the local default user is an admin; demote it
        session.execute(update(User).values(role="USER"))
        session.commit()
    denied = client.post(f"/api/runs/{run_id}/unlock", json={"reason": "Supplier sent a fix"})
    assert denied.status_code == 403 and code(denied) == "ADMIN_ONLY"
    with get_session_factory()() as session:
        session.execute(update(User).values(role="ADMIN"))
        session.commit()

    unlocked = client.post(f"/api/runs/{run_id}/unlock", json={"reason": "Supplier sent a fix"})
    assert unlocked.status_code == 200
    assert unlocked.json()["status"] == "MATCHED"
    assert unlocked.json()["unlock_reason"] == "Supplier sent a fix"
    row = rows(client, run_id)["A-1"]
    assert decide(client, run_id, row, "ACCEPT").status_code == 200
    assert rows(client, run_id)["A-1"]["decision"]["after_unlock"] is True
    events = [e["event_type"] for e in client.get(f"/api/runs/{run_id}/audit").json()]
    assert events[:3] == ["DECISION", "RUN_UNLOCKED", "RUN_LOCKED"]


def test_new_version_of_a_locked_month_is_refused(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run_id, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    client.post(f"/api/runs/{run_id}/lock", json={"allow_undecided": True})
    again = client.post("/api/runs", json={"return_period": "2026-10", "buyer_gstin": BUYER})
    assert again.status_code == 409 and code(again) == "PERIOD_LOCKED"


# --- Carry-forward edges (PER-01, PER-02) ----------------------------------------------------


def test_settled_rows_are_not_carried_and_carried_rows_match_next_month(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    october, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    by_no = rows(client, october)
    decide(client, october, by_no["A-1"], "ACCEPT")
    decide(client, october, by_no["B-1"], "REJECT")  # settled: not carried
    decide(client, october, by_no["A-2"], "DEFER")
    assert client.post(f"/api/runs/{october}/lock", json={}).json()["carried_forward"] == 1

    november, _ = month(
        client, new_run, upload, "2026-11",
        [(S1, "N-1", "02-11-2026", "500")],
        [(S1, "N-1", "02-11-2026", "500"), (S1, "A-2", "06-10-2026", "2000"),
         (S2, "B-1", "07-10-2026", "3000")],
    )  # fmt: skip
    by_no = rows(client, november)
    assert by_no["A-2"]["type"] == "MATCHED" and "CARRIED_FORWARD" in by_no["A-2"]["info"]
    assert by_no["A-2"]["books"][0]["file_name"] == "books.csv"
    assert by_no["B-1"]["type"] == "MISSING_IN_BOOKS"  # rejected in October, not offered


def test_changing_a_month_used_by_a_later_month(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    october, files = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    november, _ = month(
        client, new_run, upload, "2026-11", [(S1, "N-1", "02-11-2026", "500")],
        [(S1, "N-1", "02-11-2026", "500"), (S1, "A-2", "06-10-2026", "2000")],
    )  # fmt: skip
    assert "BOOKED_EARLIER_PERIOD" in rows(client, november)["A-2"]["info"]
    fixed = [*OCT_BOOKS, (S1, "A-3", "08-10-2026", "100")]
    replace = {"file": ("books.csv", books(fixed))}
    url = f"/api/runs/{october}/files/{files['books']['id']}"

    client.post(f"/api/runs/{november}/lock", json={"allow_undecided": True})
    blocked = client.put(url, files=replace)
    assert blocked.status_code == 409 and code(blocked) == "USED_BY_LOCKED_MONTH"
    client.post(f"/api/runs/{november}/unlock", json={"reason": "October file needs a fix"})

    assert client.put(url, files={"file": ("books.csv", books(fixed))}).status_code == 200
    assert client.get(f"/api/runs/{november}/match").json()["status"] == "IMPORTED"
    assert client.post(f"/api/runs/{november}/match").status_code == 200
    assert "BOOKED_EARLIER_PERIOD" not in rows(client, november)["A-2"]["info"]  # Oct unmatched
    assert client.post(f"/api/runs/{october}/match").status_code == 200
    assert client.post(f"/api/runs/{november}/match").status_code == 200
    assert "BOOKED_EARLIER_PERIOD" in rows(client, november)["A-2"]["info"]


# --- Run versions (PER-07) -------------------------------------------------------------------


def test_second_version_reuses_decisions_on_unchanged_rows(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    first, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    by_no = rows(client, first)
    decide(client, first, by_no["A-1"], "ACCEPT")
    decide(client, first, by_no["B-1"], "PENDING")
    changed_portal = [OCT_PORTAL[0], (S2, "B-1", "07-10-2026", "2400")]  # B-1 facts changed
    second, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, changed_portal)
    run = client.get(f"/api/runs/{second}").json()
    assert run["version"] == 2 and run["previous_run_id"] == first
    assert client.get(f"/api/runs/{second}/reusable-decisions").json() == {
        "previous_run_id": first,
        "count": 1,
    }
    assert client.post(f"/api/runs/{second}/reuse-decisions").json()["count"] == 1
    by_no = rows(client, second)
    assert by_no["A-1"]["decision"]["action"] == "ACCEPT"
    assert by_no["A-1"]["decision"]["kind"] == "REUSED"
    assert by_no["B-1"]["decision"] is None
    assert client.get(f"/api/runs/{second}/reusable-decisions").json()["count"] == 0


# --- Claim deadline (PER-05) -----------------------------------------------------------------


def test_previous_year_invoice_warns_until_decided(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run_id, _ = month(
        client, new_run, upload, "2026-11",
        [(S1, "OLD-1", "15-03-2026", "1000"), (S1, "NEW-1", "05-11-2026", "1000")], [],
    )  # fmt: skip
    by_no = rows(client, run_id)
    old = by_no["OLD-1"]
    assert "DEADLINE_NEAR" in old["info"]
    assert old["deadline"] == {"deadline": "2026-11-30", "days_left": -12}
    assert by_no["NEW-1"]["deadline"] is None
    summary = client.get(f"/api/runs/{run_id}/summary").json()
    assert summary["deadline_near"] == 1 and summary["deadline_near_tax"] == "180.00"


# --- Quarterly suppliers (PER-03, D8) --------------------------------------------------------


def test_quarterly_supplier_note_and_history_suggestion(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    for period, day in (("2026-06", "10-06-2026"), ("2026-09", "10-09-2026")):
        invoice = (S2, f"Q-{period}", day, "1000")
        month(client, new_run, upload, period, [invoice], [invoice])
    month(client, new_run, upload, "2026-08", [(S2, "Q-AUG", "10-08-2026", "900")],
          [(S1, "X-1", "01-08-2026", "10")])  # fmt: skip
    profile = client.get(f"/api/suppliers/{S2}").json()
    assert profile["quarterly_suggestion"] == {
        "portal_months": ["2026-06", "2026-09"],
        "books_only_months": ["2026-08"],
    }
    client.patch(f"/api/suppliers/{S2}", json={"files_quarterly": True})
    assert client.get(f"/api/suppliers/{S2}").json()["quarterly_suggestion"] is None
    run_id, _ = month(client, new_run, upload, "2026-10", [(S2, "Q-OCT", "10-10-2026", "900")],
                      [(S1, "X-2", "01-10-2026", "10")])  # fmt: skip
    assert "QUARTERLY_SUPPLIER" in rows(client, run_id)["Q-OCT"]["info"]


# --- Audit (arch 6.10) and export (IMS-01, SEC-02) -------------------------------------------


def test_audit_trail_follows_a_row(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    run_id, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    row = rows(client, run_id)["B-1"]
    decide(client, run_id, row, "PENDING")
    trail = client.get(f"/api/runs/{run_id}/audit?row_id={row['id']}").json()
    assert [e["event_type"] for e in trail] == ["DECISION"]  # template suggestions: no AI event
    decision = trail[0]["payload"]
    assert decision["action"] == "PENDING" and decision["followed_suggestion"] is True
    assert decision["suggestion_source"] == "TEMPLATE"
    assert decision["rule_table_version"] == "draft-1"
    assert trail[0]["actor"] == "Local user"
    everything = [e["event_type"] for e in client.get(f"/api/runs/{run_id}/audit").json()]
    assert everything[-4:] == ["RUN_MATCHED", "FILE_UPLOADED", "FILE_UPLOADED", "RUN_CREATED"]


def test_export_has_ims_actions_and_escapes_formulas(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    hostile = [(S1, "A-1", "05-10-2026", "1000"), (S1, "A-2", "06-10-2026", "2000")]
    run = new_run("2026-10")
    upload(run["id"], "books.csv", books(hostile, name="=HYPERLINK(1)"))
    upload(run["id"], "gstr2b.json", portal(OCT_PORTAL, "2026-10"), kind="GSTR2B")
    client.post(f"/api/runs/{run['id']}/match")
    by_no = rows(client, run["id"])
    decide(client, run["id"], by_no["A-1"], "ACCEPT")

    response = client.get(f"/api/runs/{run['id']}/export")
    assert response.status_code == 200
    assert f"itc-{BUYER}-2026-10-v1.xlsx" in response.headers["content-disposition"]
    book = openpyxl.load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["Read me", "Rows", "Summary", "Carried from earlier months"]
    readme = [c for r in book["Read me"].iter_rows(values_only=True) for c in r if c]
    assert any("treated as accepted" in str(c) for c in readme)
    assert any("blocked credits" in str(c) for c in readme)
    sheet = list(book["Rows"].iter_rows(values_only=True))
    header = sheet[0]
    data = {r[header.index("Books invoice no.")] or r[header.index("Portal invoice no.")]: r
            for r in sheet[1:]}  # fmt: skip
    ims = header.index("Action to take on IMS")
    assert data["A-1"][ims] == "Accept"
    assert data["A-2"][ims] == "No IMS action (not on the portal)"
    assert data["B-1"][ims] == "Not decided (IMS treats it as accepted if left)"
    assert data["A-1"][header.index("Supplier name")] == "'=HYPERLINK(1)"
    assert data["A-1"][header.index("Decided by")] == "Local user"
    assert data["A-1"][header.index("Decided at")].endswith("IST")


def test_audit_payloads_hold_no_invoice_data_and_are_never_changed(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run_id, _ = month(client, new_run, upload, "2026-10", OCT_BOOKS, OCT_PORTAL)
    decide(client, run_id, rows(client, run_id)["B-1"], "PENDING")
    client.post(f"/api/runs/{run_id}/lock", json={"allow_undecided": True})
    payloads = json.dumps([e["payload"] for e in client.get(f"/api/runs/{run_id}/audit").json()])
    for secret in ("Alpha Steel", "A-1", "B-1", "2500"):
        assert secret not in payloads, secret
    source = "\n".join(p.read_text(encoding="utf-8") for p in APP.rglob("*.py"))
    for forbidden in ("delete(AuditEvent", "update(AuditEvent", "AuditEvent.__table__.delete"):
        assert forbidden not in source
