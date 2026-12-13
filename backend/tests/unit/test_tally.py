"""Tally XML Purchase Register (Phase 8): same results as the CSV, and the reader's rules."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.importers.files import FileRejected
from app.importers.tally import open_tally_xml
from tests.conftest import BUYER, GOLDEN

NewRun = Callable[..., dict[str, Any]]
Upload = Callable[..., Any]
FOLDER = GOLDEN / "01-core-matching"


def _rows(client: TestClient, register: str, new_run: NewRun, upload: Upload) -> list[Any]:
    run = new_run("2026-11", BUYER)
    response = upload(run["id"], register, (FOLDER / register).read_bytes())
    assert response.status_code == 201, response.text
    upload(run["id"], "gstr2b.json", (FOLDER / "gstr2b.json").read_bytes(), kind="GSTR2B")
    assert client.post(f"/api/runs/{run['id']}/match").status_code == 200
    items = client.get(f"/api/runs/{run['id']}/rows?page_size=500").json()["items"]
    return sorted(
        (
            r["status"],
            r["type"],
            tuple(sorted(r["issues"])),
            tuple(sorted(r["info"])),
            tuple(sorted(i["invoice_no_raw"] for i in r["books"])),
            tuple(sorted(f"{i['file_name']}#{i['source_row_ref']}" for i in r["portal"])),
        )
        for r in items
    )


def test_golden_01_from_tally_xml_matches_exactly_like_the_csv(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    from_csv = _rows(client, "purchase_register.csv", new_run, upload)
    from_tally = _rows(client, "purchase_register_tally.xml", new_run, upload)
    assert from_tally == from_csv

    report = client.get("/api/runs/2/import-report").json()
    books = next(f for f in report["files"] if f["kind"] == "PURCHASE_REGISTER")
    assert books["file_format"] == "XML" and books["status"] == "PARSED"
    tally = books["report"]["tally"]
    assert tally["skipped"] == {"Sales": 1, "cancelled or optional": 1}
    assert tally["imported"] == tally["vouchers"] - 2
    assert tally["ledgers"]["CGST: Input CGST"] > 0
    assert "taxable: Purchase Accounts" in tally["ledgers"]


def voucher(body: str, vtype: str = "Purchase") -> str:
    return (
        f"<TALLYMESSAGE><VOUCHER VCHTYPE='{vtype}'><DATE>20261105</DATE>"
        f"<VOUCHERTYPENAME>{vtype}</VOUCHERTYPENAME><REFERENCE>T-1</REFERENCE>"
        "<PARTYLEDGERNAME>Alpha &amp; Sons</PARTYLEDGERNAME>"
        f"<PARTYGSTIN>27ZZZCA0001A1Z4</PARTYGSTIN>{body}</VOUCHER></TALLYMESSAGE>"
    )


def entry(name: str, amount: str, party: bool = False) -> str:
    flag = "<ISPARTYLEDGER>Yes</ISPARTYLEDGER>" if party else ""
    return (
        f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{name}</LEDGERNAME>{flag}"
        f"<AMOUNT>{amount}</AMOUNT></ALLLEDGERENTRIES.LIST>"
    )


def table(xml: str, encoding: str = "utf-8") -> list[list[Any]]:
    declaration = f'<?xml version="1.0" encoding="{encoding.upper()}"?>'
    data = f"{declaration}<ENVELOPE><BODY>{xml}</BODY></ENVELOPE>".encode(encoding)
    source = open_tally_xml(data, 1000)
    return source.load(source.sheets[0]).rows


def test_ledgers_are_read_by_name() -> None:
    rows = table(
        voucher(
            entry("Alpha &amp; Sons", "1062.40", party=True)
            + entry("Purchase @ 5%", "-500.00")
            + entry("Input UTGST 2.5%", "-12.50")
            + entry("Central Tax Input", "-12.50")
            + entry("Round Off", "-0.40")
            + "<ALLINVENTORYENTRIES.LIST><AMOUNT>-500.00</AMOUNT></ALLINVENTORYENTRIES.LIST>"
        )
    )
    header, row = rows[0], dict(zip(rows[0], rows[1], strict=True))
    assert header[:5] == [
        "Supplier GSTIN",
        "Supplier Name",
        "Invoice No",
        "Invoice Date",
        "Doc Type",
    ]
    assert row["Supplier Name"] == "Alpha & Sons" and row["Invoice No"] == "T-1"
    assert row["Invoice Date"] == "05-11-2026" and row["Doc Type"] == "Invoice"
    assert (row["Taxable Value"], row["CGST"], row["SGST"], row["IGST"]) == (
        "1000.00",
        "12.50",
        "12.50",
        "0",
    )
    assert row["Invoice Value"] == "1062.40"


def test_voucher_types_and_skipping() -> None:
    rows = table(
        voucher(entry("Purchase", "-10"), "Debit Note")
        + voucher(entry("Purchase", "-10"), "Credit Note")
        + voucher(entry("Sales", "10"), "Sales")
        + voucher("<ISOPTIONAL>Yes</ISOPTIONAL>" + entry("Purchase", "-10"))
        + voucher(entry("Purchase", "-10"), "Purchase (Imports)")
    )
    assert [r[4] for r in rows[1:]] == ["Credit Note", "Debit Note", "Invoice"]


def test_utf16_and_control_characters_are_handled() -> None:
    xml = voucher(entry("Purchase&#4;", "-100") + entry("Freight\x07", "-20"))
    assert table(xml, encoding="utf-16")[1][5] == "120"
    assert table(xml, encoding="utf-16-le")[1][5] == "120"  # no byte-order mark
    assert table(xml, encoding="utf-8")[1][5] == "120"


def test_unsafe_damaged_and_empty_files_are_refused() -> None:
    dtd = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "boom">]><ENVELOPE>&e;</ENVELOPE>'
    with pytest.raises(FileRejected) as unsafe:
        open_tally_xml(dtd, 10)
    assert unsafe.value.code == "UNSAFE_FILE"
    with pytest.raises(FileRejected) as damaged:
        open_tally_xml(b"<ENVELOPE><VOUCHER>", 10)
    assert damaged.value.code == "FILE_DAMAGED"
    with pytest.raises(FileRejected) as empty:
        open_tally_xml(f"<ENVELOPE>{voucher('', 'Sales')}</ENVELOPE>".encode(), 10)
    assert empty.value.code == "EMPTY_FILE" and "1 other" in empty.value.message


def test_xml_goes_in_the_register_box_only(
    client: TestClient, new_run: NewRun, upload: Upload
) -> None:
    run = new_run("2026-11", BUYER)
    data = (FOLDER / "purchase_register_tally.xml").read_bytes()
    wrong = upload(run["id"], "tally.xml", data, kind="GSTR2B")
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "WRONG_SLOT"
