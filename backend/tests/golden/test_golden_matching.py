"""Golden datasets: matching gives exactly the expected rows and hints (Phase 2 exit)."""

import json
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import GOLDEN

NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]
RowKey = tuple[
    str, str, frozenset[str], frozenset[str], str, frozenset[str], frozenset[str], frozenset[str]
]


def expected(name: str) -> dict[str, Any]:
    return json.loads((GOLDEN / name / "expected.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def refs(invoices: list[dict[str, Any]]) -> frozenset[str]:
    return frozenset(f"{i['file_name']}#{i['source_row_ref']}" for i in invoices)


def actual_key(row: dict[str, Any]) -> RowKey:
    return (
        row["status"],
        row["type"],
        frozenset(row["issues"]),
        frozenset(row["info"]),
        row["rule_action"],
        refs(row["books"]),
        refs(row["portal"]),
        refs(row["candidates"]),
    )


def expected_key(row: dict[str, Any]) -> RowKey:
    return (
        row["status"],
        row["type"],
        frozenset(row["issues"]),
        frozenset(row["info"]),
        row["rule_action"],
        frozenset(row["books"]),
        frozenset(row["portal"]),
        frozenset(row["candidates"]),
    )


def all_rows(client: TestClient, run_id: int) -> list[dict[str, Any]]:
    page = client.get(f"/api/runs/{run_id}/rows?page_size=500").json()
    assert page["total"] == len(page["items"])
    return page["items"]  # type: ignore[no-any-return]


def import_and_match(
    client: TestClient,
    new_run: NewRun,
    upload: Upload,
    folder: str,
    period: str,
    buyer: str,
    registers: list[str],
    portals: list[str],
) -> int:
    run = new_run(period, buyer)
    for name in registers:
        response = upload(run["id"], name, (GOLDEN / folder / name).read_bytes())
        assert response.status_code == 201, response.text
    for name in portals:
        response = upload(run["id"], name, (GOLDEN / folder / name).read_bytes(), kind="GSTR2B")
        assert response.status_code == 201, response.text
    response = client.post(f"/api/runs/{run['id']}/match")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "MATCHED"
    return int(run["id"])


def assert_rows(actual: list[dict[str, Any]], wanted: list[dict[str, Any]]) -> None:
    got = {actual_key(r): r for r in actual}
    problems = []
    for row in wanted:
        if expected_key(row) not in got:
            close = [
                (r["status"], r["type"], r["issues"], r["info"])
                for r in actual
                if refs(r["books"]) == frozenset(row["books"])
                and refs(r["portal"]) == frozenset(row["portal"])
            ]
            problems.append(f"{row['case']}: expected {expected_key(row)[:5]}, got {close}")
    assert not problems, "\n".join(problems)
    assert len(actual) == len(wanted), f"{len(actual)} rows, expected {len(wanted)}"


def test_dataset_01_core_matching(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    exp = expected("01-core-matching")
    run_id = import_and_match(
        client,
        new_run,
        upload,
        "01-core-matching",
        exp["period"],
        exp["buyer_gstin"],
        ["purchase_register.csv"],
        ["gstr2b.json"],
    )
    rows = all_rows(client, run_id)
    assert_rows(rows, exp["expected_rows"])

    hints = {
        (r["hint"]["hint_type"], next(iter(refs(r["books"]))))
        for r in rows
        if r["hint"] and r["books"]
    }
    by_id = {r["id"]: r for r in rows}
    hint_pairs = {
        (
            r["hint"]["hint_type"],
            next(iter(refs(r["books"]))),
            next(iter(refs(by_id[r["hint"]["other_row_id"]]["portal"]))),
        )
        for r in rows
        if r["hint"] and r["books"]
    }
    assert hint_pairs == {(h["hint_type"], h["books"], h["portal"]) for h in exp["expected_hints"]}
    assert len(hints) == len(exp["expected_hints"])


def test_dataset_02_messy_formats_all_match(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    exp = expected("02-messy-formats")
    for set_name, files in exp["files"].items():
        run_id = import_and_match(
            client,
            new_run,
            upload,
            "02-messy-formats",
            exp["period"],
            exp["buyer_gstin"],
            [files["purchase_register"]],
            files["portal"],
        )
        wanted = [r for r in exp["expected_rows"] if r["file_set"] == set_name]
        assert_rows(all_rows(client, run_id), wanted)


def _month(exp: dict[str, Any], period: str) -> tuple[list[str], list[str]]:
    files = exp["files"][period]
    return [files["purchase_register"]], files["portal"]


def test_dataset_03_october_alone(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    exp = expected("03-two-month-carry-forward")
    registers, portals = _month(exp, "2026-10")
    run_id = import_and_match(
        client, new_run, upload, "03-two-month-carry-forward", "2026-10", exp["buyer_gstin"],
        registers, portals,
    )  # fmt: skip
    wanted = [r for r in exp["expected_rows"] if r["period"] == "2026-10"]
    assert_rows(all_rows(client, run_id), wanted)


def test_dataset_03_november_without_carry_forward(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    """Until Phase 6 carries October's open items forward, the late-filed and amended
    October invoices show as missing in books in November."""
    exp = expected("03-two-month-carry-forward")
    registers, portals = _month(exp, "2026-11")
    run_id = import_and_match(
        client, new_run, upload, "03-two-month-carry-forward", "2026-11", exp["buyer_gstin"],
        registers, portals,
    )  # fmt: skip
    rows = all_rows(client, run_id)
    t04 = next(r for r in exp["expected_rows"] if r["case"] == "T04")
    assert expected_key(t04) in {actual_key(r) for r in rows}
    missing = sorted((r["type"], tuple(r["info"])) for r in rows if r["type"] != "MATCHED")
    assert missing == [("MISSING_IN_BOOKS", ()), ("MISSING_IN_BOOKS", ("AMENDED",))]


def _decide(client: TestClient, run_id: int, books_ref: str, action: str) -> None:
    row = next(r for r in all_rows(client, run_id) if books_ref in refs(r["books"]))
    body = {
        "row_ids": [row["id"]],
        "action": action,
        "row_versions": {str(row["id"]): row["row_version"]},
        "note": None if action == row["rule_action"] else "Golden scenario decision",
    }
    response = client.post(f"/api/runs/{run_id}/decisions", json=body)
    assert response.status_code == 200, response.text


def test_dataset_03_november_with_carry_forward(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    """October is decided and locked; its open items match November's GSTR-2B (PER-01),
    including an October invoice the supplier amended in November (DOC-05, DOC-06)."""
    exp = expected("03-two-month-carry-forward")
    folder = "03-two-month-carry-forward"
    registers, portals = _month(exp, "2026-10")
    october = import_and_match(
        client, new_run, upload, folder, "2026-10", exp["buyer_gstin"], registers, portals
    )
    for decision in exp["decisions_before_lock"]["2026-10"]:
        _decide(client, october, decision["books"], decision["action"])
    locked = client.post(f"/api/runs/{october}/lock", json={})
    assert locked.status_code == 200, locked.text
    assert locked.json()["carried_forward"] == len(exp["expected_open_items_after_lock"]["2026-10"])

    registers, portals = _month(exp, "2026-11")
    november = import_and_match(
        client, new_run, upload, folder, "2026-11", exp["buyer_gstin"], registers, portals
    )
    wanted = [r for r in exp["expected_rows"] if r["period"] == "2026-11"]
    assert_rows(all_rows(client, november), wanted)

    items = client.get(f"/api/runs/{november}/open-items").json()
    assert sorted((i["invoice_no"], i["from_period"]) for i in items) == [
        ("BP-801", "2026-10"),
        ("IH-90", "2026-10"),
    ]
    assert all(i["matched_row_id"] and i["status"] == "OPEN" for i in items)
    assert client.post(f"/api/runs/{november}/lock", json={}).status_code == 200
    settled = client.get(f"/api/runs/{november}/open-items").json()
    assert {i["status"] for i in settled} == {"MATCHED"}


def test_dataset_03_november_finds_october_books_without_a_lock(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    """October not locked: the late-filed invoice is still found in October's books
    (PER-02); the amended invoice links to its October original (DOC-06)."""
    exp = expected("03-two-month-carry-forward")
    folder = "03-two-month-carry-forward"
    for period in ("2026-10", "2026-11"):
        registers, portals = _month(exp, period)
        run_id = import_and_match(
            client, new_run, upload, folder, period, exp["buyer_gstin"], registers, portals
        )
    rows = {r["type"] + "/" + ",".join(sorted(r["info"])): r for r in all_rows(client, run_id)}
    earlier = rows["MATCHED/BOOKED_EARLIER_PERIOD"]
    assert refs(earlier["books"]) == {"purchase_register_2026-10.csv#line:3"}
    amended = rows["MISSING_IN_BOOKS/AMENDED"]
    assert refs(amended["superseded"]) == {"gstr2b_2026-10.json#b2b/1/inv/0"}
    detail = client.get(f"/api/runs/{run_id}/rows/{amended['id']}").json()
    original = next(d for d in detail["issue_details"] if d["type"] == "AMENDED")
    assert original["details"]["original_period"] == "2026-10"
    info = next(d for d in client.get(f"/api/runs/{run_id}/rows/{earlier['id']}").json()[
        "issue_details"] if d["type"] == "BOOKED_EARLIER_PERIOD")  # fmt: skip
    assert info["details"] == {"period": "2026-10"}
