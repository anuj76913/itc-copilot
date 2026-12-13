"""Import API flows (arch 9): runs, uploads, column mapping, templates, replacement, report."""

import json
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import BUYER

S1 = "27ZZZCA0001A1Z4"
CLEAN = "Supplier GSTIN,Invoice No,Invoice Date,Taxable Value,IGST,CGST,SGST\n"
ODD = "Vendor Code,Bill Ref,Posting Dt,Net Amt,Central Tx,State Tx\n"
NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]


def clean_csv(*numbers: str) -> bytes:
    rows = "".join(f"{S1},{n},04-11-2026,1000,0,90,90\n" for n in numbers)
    return (CLEAN + rows).encode()


def odd_csv(*numbers: str) -> bytes:
    rows = "".join(f"{S1},{n},04-11-2026,1000,90,90\n" for n in numbers)
    return (ODD + rows).encode()


def portal_json(period: str = "112026", number: str = "INV-1") -> bytes:
    doc = {
        "inum": number,
        "dt": "04-11-2026",
        "val": 1180,
        "rev": "N",
        "itcavl": "Y",
        "items": [{"txval": 1000, "cgst": 90, "sgst": 90}],
    }
    data = {"gstin": BUYER, "rtnprd": period, "docdata": {"b2b": [{"ctin": S1, "inv": [doc]}]}}
    return json.dumps({"data": data}).encode()


ODD_MAPPING = {
    "supplier_gstin": "Vendor Code",
    "invoice_no": "Bill Ref",
    "invoice_date": "Posting Dt",
    "taxable_value": "Net Amt",
    "cgst": "Central Tx",
    "sgst": "State Tx",
}


# --- Runs ------------------------------------------------------------------------------


def test_create_run_and_versions(client: TestClient, new_run: NewRun) -> None:
    first = new_run()
    assert first["version"] == 1 and first["previous_run_id"] is None
    second = new_run()  # PER-07: same period again -> new version
    assert second["version"] == 2 and second["previous_run_id"] == first["id"]
    listed = client.get("/api/runs").json()
    assert [r["id"] for r in listed] == [second["id"], first["id"]]


def test_create_run_validation(client: TestClient) -> None:
    def code(period: str, gstin: str = BUYER) -> str:
        body = client.post("/api/runs", json={"return_period": period, "buyer_gstin": gstin})
        return body.json()["error"]["code"]  # type: ignore[no-any-return]

    assert code("2026-13") == "PERIOD_INVALID"
    assert code("Nov 2026") == "PERIOD_INVALID"
    assert code("2027-01") == "PERIOD_IN_FUTURE"  # PER-09
    assert code("2026-11", "27ZZZCB0001B1Z0") == "GSTIN_INVALID"


def test_unknown_run_is_404_with_error_shape(client: TestClient) -> None:
    body = client.get("/api/runs/999").json()
    assert body["error"]["code"] == "not_found"


def test_mapping_fields_endpoint(client: TestClient) -> None:
    fields = {f["name"]: f for f in client.get("/api/import/fields").json()}
    assert fields["invoice_no"]["required"] is True
    assert fields["cess"]["required"] is False


# --- Uploads ---------------------------------------------------------------------------


def test_clean_upload_parses_and_lists_invoices(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run = new_run()
    body = upload(run["id"], "books.csv", clean_csv("INV-1", "INV-2")).json()
    assert body["status"] == "PARSED"
    assert body["mapping_confirmed"] is False  # auto-mapped: user still confirms
    assert body["report"]["counts"]["invoices"] == 2
    assert body["report"]["preview"][0]["row"] == 2
    page = client.get(f"/api/runs/{run['id']}/invoices?source=BOOKS").json()
    assert page["total"] == 2
    assert page["items"][0]["invoice_no_raw"] == "INV-1"
    assert page["items"][0]["financial_year"] == "2026-27"


def test_duplicate_file_refused(new_run: NewRun, upload: Upload) -> None:  # IMP-15
    run = new_run()
    assert upload(run["id"], "books.csv", clean_csv("INV-1")).status_code == 201
    response = upload(run["id"], "copy.csv", clean_csv("INV-1"))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_FILE"


def test_unknown_headers_need_mapping_then_confirm(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run = new_run()
    body = upload(run["id"], "odd.csv", odd_csv("INV-1")).json()
    assert body["status"] == "NEEDS_MAPPING"
    assert "invoice_no" in body["report"]["missing_required"]
    assert body["report"]["headers"][0] == "Vendor Code"

    response = client.put(
        f"/api/runs/{run['id']}/column-mapping",
        json={"file_id": body["id"], "mapping": ODD_MAPPING},
    )
    assert response.status_code == 200, response.text
    mapped = response.json()
    assert mapped["status"] == "PARSED"
    assert mapped["mapping_confirmed"] is True
    assert mapped["report"]["counts"]["invoices"] == 1


def test_saved_template_applies_to_next_file(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run = new_run()
    first = upload(run["id"], "odd.csv", odd_csv("INV-1")).json()
    client.put(
        f"/api/runs/{run['id']}/column-mapping",
        json={
            "file_id": first["id"],
            "mapping": ODD_MAPPING,
            "save_template": True,
            "template_name": "Our SAP export",
        },
    )
    second = upload(new_run()["id"], "odd-next-month.csv", odd_csv("INV-7")).json()
    assert second["status"] == "PARSED"
    assert second["mapping_confirmed"] is True
    assert second["report"]["template"]["name"] == "Our SAP export"


def test_mapping_errors(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    run = new_run()
    file_id = upload(run["id"], "odd.csv", odd_csv("INV-1")).json()["id"]
    url = f"/api/runs/{run['id']}/column-mapping"

    def code(body: dict[str, Any]) -> str:
        return client.put(url, json={"file_id": file_id, **body}).json()["error"]["code"]  # type: ignore[no-any-return]

    assert code({"mapping": {**ODD_MAPPING, "colour": "Net Amt"}}) == "MAPPING_INVALID"
    assert code({"mapping": {**ODD_MAPPING, "invoice_no": "Nope"}}) == "MAPPING_INVALID"
    incomplete = {k: v for k, v in ODD_MAPPING.items() if k != "invoice_no"}
    assert code({"mapping": incomplete}) == "MAPPING_INCOMPLETE"
    assert code({"mapping": ODD_MAPPING, "header_row": 99}) == "HEADER_ROW_INVALID"
    assert code({"mapping": ODD_MAPPING, "header_row": 2}) == "MAPPING_INVALID"


def test_header_row_chosen_by_user(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    run = new_run()
    data = ("Report generated 01-12-2026\n" + ODD + f"{S1},INV-1,04-11-2026,1000,90,90\n").encode()
    body = upload(run["id"], "odd.csv", data).json()
    assert body["status"] == "NEEDS_MAPPING"
    response = client.put(
        f"/api/runs/{run['id']}/column-mapping",
        json={"file_id": body["id"], "header_row": 2, "mapping": ODD_MAPPING},
    ).json()
    assert response["status"] == "PARSED"
    assert response["header_row"] == 2
    assert response["report"]["skipped_rows"] == [{"ref": "line:1", "reason": "TITLE_ROW"}]


def test_replace_file(client: TestClient, new_run: NewRun, upload: Upload) -> None:  # IMP-16
    run = new_run()
    old = upload(run["id"], "books.csv", clean_csv("INV-1")).json()
    response = client.put(
        f"/api/runs/{run['id']}/files/{old['id']}",
        files={"file": ("books-fixed.csv", clean_csv("INV-1", "INV-2"))},
    )
    assert response.status_code == 200, response.text
    new = response.json()
    assert new["id"] != old["id"]
    report = client.get(f"/api/runs/{run['id']}/import-report").json()
    assert [f["id"] for f in report["files"]] == [new["id"]]
    assert report["replaced_files"][0]["replaced_by_id"] == new["id"]
    assert report["totals"]["books_invoices"] == 2
    again = client.put(
        f"/api/runs/{run['id']}/files/{old['id']}",
        files={"file": ("x.csv", clean_csv("INV-9"))},
    )
    assert again.json()["error"]["code"] == "FILE_ALREADY_REPLACED"


def test_report_ready_for_matching(client: TestClient, new_run: NewRun, upload: Upload) -> None:
    run = new_run()
    url = f"/api/runs/{run['id']}/import-report"
    assert client.get(url).json()["ready_for_matching"] is False
    upload(run["id"], "books.csv", clean_csv("INV-1"))
    upload(run["id"], "gstr2b.json", portal_json(), kind="GSTR2B")
    report = client.get(url).json()
    assert report["ready_for_matching"] is True
    assert report["totals"]["books_invoices"] == 1
    assert report["totals"]["portal_invoices"] == 1
    portal_file = next(f for f in report["files"] if f["kind"] == "GSTR2B")
    assert portal_file["report"]["portal"]["sections"] == {"b2b": 1}


def test_portal_for_other_period(new_run: NewRun, upload: Upload) -> None:  # IMP-17
    run = new_run()
    response = upload(run["id"], "gstr2b.json", portal_json(period="102026"), kind="GSTR2B")
    assert response.json()["error"]["code"] == "PORTAL_OTHER_PERIOD"


def test_sheet_with_invoices_is_chosen_and_user_can_switch(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:  # IMP-05
    import io

    import openpyxl

    wb = openpyxl.Workbook()
    notes = wb.active
    assert notes is not None
    notes.title = "Notes"
    notes.append(["Exported from accounts on 01-12-2026"])
    data = wb.create_sheet("Purchases")
    data.append(CLEAN.strip().split(","))
    data.append([S1, "INV-1", "04-11-2026", 1000, 0, 90, 90])
    buffer = io.BytesIO()
    wb.save(buffer)

    run = new_run()
    body = upload(run["id"], "books.xlsx", buffer.getvalue()).json()
    assert body["sheet_name"] == "Purchases"
    assert body["report"]["sheets"] == ["Notes", "Purchases"]
    assert body["status"] == "PARSED"

    switched = client.put(
        f"/api/runs/{run['id']}/column-mapping",
        json={"file_id": body["id"], "sheet": "Notes", "mapping": body["mapping"]},
    ).json()
    assert switched["error"]["code"] == "MAPPING_INVALID"  # Notes has none of those columns
    missing = client.put(
        f"/api/runs/{run['id']}/column-mapping",
        json={"file_id": body["id"], "sheet": "Nope", "mapping": body["mapping"]},
    ).json()
    assert missing["error"]["code"] == "SHEET_NOT_FOUND"


def test_a_month_holds_one_file_of_each_kind(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    """A second Purchase Register (any format) replaces the first; same for GSTR-2B."""
    run = new_run()
    first = upload(run["id"], "tally.csv", _one_file_register("A-1"))
    assert first.status_code == 201
    second = upload(run["id"], "sap.csv", _one_file_register("B-2"))
    assert second.status_code == 201
    report = client.get(f"/api/runs/{run['id']}/import-report").json()
    assert [f["original_name"] for f in report["files"]] == ["sap.csv"]
    assert [f["original_name"] for f in report["replaced_files"]] == ["tally.csv"]
    numbers = [
        i["invoice_no_raw"] for i in client.get(f"/api/runs/{run['id']}/invoices").json()["items"]
    ]
    assert numbers == ["B-2"]
    again = upload(run["id"], "sap-copy.csv", _one_file_register("B-2"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "DUPLICATE_FILE"


def _one_file_register(number: str) -> bytes:
    return (
        "Supplier GSTIN,Supplier Name,Invoice No,Invoice Date,Taxable Value,IGST,CGST,SGST\n"
        f"27ZZZCA0001A1Z4,Alpha,{number},04-11-2026,1000,0,90,90\n"
    ).encode()
