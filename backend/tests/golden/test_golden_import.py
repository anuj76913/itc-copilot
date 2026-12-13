"""Golden datasets import through the API exactly as expected (Phase 1 exit criterion)."""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import GOLDEN

NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]


def expected(name: str) -> dict[str, Any]:
    return json.loads((GOLDEN / name / "expected.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def invoices(client: TestClient, run_id: int, source: str) -> list[dict[str, Any]]:
    page = client.get(f"/api/runs/{run_id}/invoices?source={source}&limit=1000").json()
    return page["items"]  # type: ignore[no-any-return]


def file_refs(exp: dict[str, Any], prefix: str) -> set[str]:
    refs = set()
    for row in exp["expected_rows"]:
        for ref in row["books"] + row["portal"] + row["candidates"]:
            name, _, locator = ref.partition("#")
            if name.startswith(prefix):
                refs.add(locator)
    return refs


def test_dataset_01_imports_every_record(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    exp = expected("01-core-matching")
    folder = GOLDEN / "01-core-matching"
    run = new_run(exp["period"], exp["buyer_gstin"])
    books = upload(
        run["id"], "purchase_register.csv", (folder / "purchase_register.csv").read_bytes()
    )
    portal = upload(run["id"], "gstr2b.json", (folder / "gstr2b.json").read_bytes(), kind="GSTR2B")
    assert books.status_code == 201 and portal.status_code == 201, (books.text, portal.text)
    assert books.json()["report"]["invalid_rows"] == []

    books_refs = {i["source_row_ref"] for i in invoices(client, run["id"], "BOOKS")}
    portal_refs = {i["source_row_ref"] for i in invoices(client, run["id"], "PORTAL")}
    assert books_refs == file_refs(exp, "purchase_register")
    assert portal_refs == file_refs(exp, "gstr2b")

    by_ref = {i["source_row_ref"]: i for i in invoices(client, run["id"], "BOOKS")}
    assert by_ref["line:4"]["financial_year"] == "2025-26"  # C03, FY collision
    portal_by_ref = {i["source_row_ref"]: i for i in invoices(client, run["id"], "PORTAL")}
    impg = next(i for i in portal_by_ref.values() if i["portal_section"] == "IMPG")
    assert impg["not_applicable_reason"] == "IMPORT_OF_GOODS"
    assert any(i["reverse_charge"] for i in portal_by_ref.values())
    assert any(not i["itc_available"] for i in portal_by_ref.values())
    amended = next(i for i in portal_by_ref.values() if i["portal_section"] == "B2BA")
    assert amended["amends_invoice_no"] == "IH-60"


def test_dataset_02_messy_formats(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    """Each export format is its own month's Purchase Register, with its own GSTR-2B."""
    exp = expected("02-messy-formats")
    folder = GOLDEN / "02-messy-formats"
    reports = {}
    actual: dict[str, dict[str, Any]] = {}
    for files in exp["files"].values():
        run = new_run(exp["period"], exp["buyer_gstin"])
        name = files["purchase_register"]
        response = upload(run["id"], name, (folder / name).read_bytes())
        assert response.status_code == 201, response.text
        reports[name] = response.json()
        for portal_name in files["portal"]:
            data = (folder / portal_name).read_bytes()
            assert upload(run["id"], portal_name, data, kind="GSTR2B").status_code == 201
        actual |= {f"{name}#{i['source_row_ref']}": i for i in invoices(client, run["id"], "BOOKS")}

    expected_import = exp["expected_import"]
    for name, report in reports.items():
        want = expected_import[name]
        got = report["report"]
        assert report["status"] == "PARSED"
        assert report["header_row"] == want["header_row"]
        if "sheet" in want:
            assert report["sheet_name"] == want["sheet"]
        if "encoding" in want:
            assert (report["encoding"], report["delimiter"]) == (
                want["encoding"],
                want["delimiter"],
            )

        def pairs(items: list[dict[str, Any]], file: str = name) -> set[tuple[str, str]]:
            return {(f"{file}#{i['ref']}", i["reason"]) for i in items}

        assert pairs(got["invalid_rows"]) == {(r["ref"], r["reason"]) for r in want["invalid_rows"]}
        assert pairs(got["skipped_rows"]) == {
            (r["ref"], r["reason"]) for r in want.get("skipped_rows", [])
        }
        assert pairs(got["left_out_rows"]) == {
            (r["ref"], r["reason"]) for r in want.get("left_out_rows", [])
        }

    assert set(actual) == {i["ref"] for i in expected_import["invoices"]}
    for want in expected_import["invoices"]:
        got = actual[want["ref"]]
        for key in ("supplier_gstin", "invoice_no_raw", "invoice_date", "doc_type"):
            assert got[key] == want[key], (want["ref"], key)
        for key in ("taxable_value", "igst", "cgst", "sgst", "cess"):
            assert Decimal(got[key]) == Decimal(want[key]), (want["ref"], key)


def test_dataset_03_both_months_import(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    exp = expected("03-two-month-carry-forward")
    folder = GOLDEN / "03-two-month-carry-forward"
    for period, files in exp["files"].items():
        run = new_run(period, exp["buyer_gstin"])
        register = files["purchase_register"]
        assert upload(run["id"], register, (folder / register).read_bytes()).status_code == 201
        for portal in files["portal"]:
            response = upload(run["id"], portal, (folder / portal).read_bytes(), kind="GSTR2B")
            assert response.status_code == 201, response.text
        report = client.get(f"/api/runs/{run['id']}/import-report").json()
        assert report["ready_for_matching"] is True

    # The October GSTR-2B cannot be loaded into a November run (IMP-17).
    november = new_run("2026-11", exp["buyer_gstin"])
    october_portal = (folder / exp["files"]["2026-10"]["portal"][0]).read_bytes()
    response = upload(november["id"], "oct.json", october_portal, kind="GSTR2B")
    assert response.json()["error"]["code"] == "PORTAL_OTHER_PERIOD"
