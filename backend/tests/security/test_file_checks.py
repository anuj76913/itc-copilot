"""Unsafe and unacceptable uploads (IMP-01, IMP-02, IMP-07, IMP-14, IMP-27, SEC-01, SEC-03)."""

import io
import json
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
import pytest
import xlwt  # type: ignore[import-untyped]
from fastapi.testclient import TestClient

from tests.conftest import BUYER

CSV_HEADER = "Supplier GSTIN,Invoice No,Invoice Date,Taxable Value,IGST,CGST,SGST\n"
Upload = Callable[..., Any]


def xlsx_bytes(rows: list[list[Any]], sheets: tuple[str, ...] = ("Sheet1",)) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = sheets[0]
    for r in rows:
        ws.append(r)
    for name in sheets[1:]:
        wb.create_sheet(name)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def rezip(data: bytes, change: Callable[[str, bytes], bytes], extra: dict[str, bytes]) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            target.writestr(info.filename, change(info.filename, source.read(info.filename)))
        for name, content in extra.items():
            target.writestr(name, content)
    return out.getvalue()


def error_code(response: Any) -> str:
    return response.json()["error"]["code"]  # type: ignore[no-any-return]


@pytest.fixture
def run_id(new_run: Callable[..., dict[str, Any]]) -> int:
    return int(new_run()["id"])


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("register.xlsm", "MACRO_WORKBOOK"),
        ("register.xlsb", "MACRO_WORKBOOK"),
        ("register.pdf", "INVALID_FILE_TYPE"),
        ("register.txt", "INVALID_FILE_TYPE"),
        ("register", "INVALID_FILE_TYPE"),
    ],
)
def test_rejected_extensions(upload: Upload, run_id: int, name: str, code: str) -> None:
    response = upload(run_id, name, b"anything")
    assert response.status_code == 422
    assert error_code(response) == code


def test_macro_inside_xlsx_rejected(upload: Upload, run_id: int) -> None:  # IMP-07
    data = rezip(xlsx_bytes([["a"]]), lambda _n, b: b, {"xl/vbaProject.bin": b"\x00" * 10})
    assert error_code(upload(run_id, "register.xlsx", data)) == "MACRO_WORKBOOK"


def test_password_protected_xlsx_rejected(upload: Upload, run_id: int) -> None:  # IMP-07
    # Encrypted .xlsx files are OLE compound documents, not zip archives.
    data = bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 512
    response = upload(run_id, "register.xlsx", data)
    assert error_code(response) == "PASSWORD_PROTECTED"
    assert "password" in response.json()["error"]["message"]


def test_zip_bomb_rejected(upload: Upload, run_id: int) -> None:  # IMP-27, SEC-01
    data = rezip(xlsx_bytes([["a"]]), lambda _n, b: b, {"xl/bomb.bin": b"\x00" * (12 * 2**20)})
    assert len(data) < 1_000_000
    assert error_code(upload(run_id, "register.xlsx", data)) == "UNSAFE_FILE"


def test_xml_entities_rejected(upload: Upload, run_id: int) -> None:  # IMP-27, SEC-01
    def add_entity(name: str, content: bytes) -> bytes:
        if name == "xl/worksheets/sheet1.xml":
            text = content.decode()
            declaration_end = text.index("?>") + 2 if text.startswith("<?xml") else 0
            doctype = '<!DOCTYPE x [<!ENTITY boom "boom">]>'
            return (text[:declaration_end] + doctype + text[declaration_end:]).encode()
        return content

    data = rezip(xlsx_bytes([["Invoice No"], ["1"]]), add_entity, {})
    assert error_code(upload(run_id, "register.xlsx", data)) == "UNSAFE_FILE"


def test_damaged_xlsx(upload: Upload, run_id: int) -> None:
    assert error_code(upload(run_id, "register.xlsx", b"PK\x03\x04garbage")) == "FILE_DAMAGED"


def test_too_large(upload: Upload, run_id: int, monkeypatch: pytest.MonkeyPatch) -> None:  # IMP-14
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    from app.settings import get_settings

    get_settings.cache_clear()
    response = upload(run_id, "register.csv", b"a" * (1024 * 1024 + 10))
    assert response.status_code == 413
    assert error_code(response) == "FILE_TOO_LARGE"


@pytest.mark.parametrize("data", [b"", b"   \n", CSV_HEADER.encode()])
def test_empty_or_headers_only(upload: Upload, run_id: int, data: bytes) -> None:  # IMP-01
    response = upload(run_id, "register.csv", data)
    assert error_code(response) == "EMPTY_FILE"
    assert "No invoices found" in response.json()["error"]["message"]


def test_json_in_register_slot(upload: Upload, run_id: int) -> None:  # IMP-02
    response = upload(run_id, "gstr2b.json", b'{"data": {}}')
    assert error_code(response) == "WRONG_SLOT"
    assert "GSTR-2B" in response.json()["error"]["message"]


def test_csv_in_portal_slot(upload: Upload, run_id: int) -> None:  # IMP-02
    response = upload(run_id, "register.csv", CSV_HEADER.encode(), kind="GSTR2B")
    assert error_code(response) == "WRONG_SLOT"
    assert "Purchase Register" in response.json()["error"]["message"]


def test_gstr2b_excel_in_register_slot(upload: Upload, run_id: int) -> None:  # IMP-02
    data = xlsx_bytes([["Read me"]], sheets=("Read me", "B2B", "B2BA", "B2B-CDNR"))
    response = upload(run_id, "gstr2b.xlsx", data)
    assert error_code(response) == "WRONG_SLOT"
    assert "JSON" in response.json()["error"]["message"]


def test_file_name_never_used_as_path(
    client: TestClient, upload: Upload, run_id: int, tmp_path: Path
) -> None:  # SEC-03
    gstin = "27ZZZCA0001A1Z4"
    data = (CSV_HEADER + f"{gstin},INV-1,04-11-2026,1000,0,90,90\n").encode()
    body = upload(run_id, "../../etc/evil.csv", data).json()
    assert body["original_name"] == "evil.csv"
    stored = list((tmp_path / "uploads").iterdir())
    assert len(stored) == 1
    assert stored[0].name.isalnum() and len(stored[0].name) == 32
    assert stored[0].read_bytes() == data  # stored unchanged


def test_portal_file_for_other_buyer_rejected(upload: Upload, run_id: int) -> None:
    data = json.dumps(
        {"data": {"gstin": "29ZZZCB0001B1ZY", "rtnprd": "112026", "docdata": {}}}
    ).encode()
    assert error_code(upload(run_id, "gstr2b.json", data, kind="GSTR2B")) in (
        "PORTAL_OTHER_GSTIN",
        "PORTAL_INVALID",
    )


def test_xls_workbook_imports(upload: Upload, run_id: int) -> None:
    book = xlwt.Workbook()
    sheet = book.add_sheet("Purchases")
    header = ["Supplier GSTIN", "Invoice No", "Invoice Date", "Taxable Value", "CGST", "SGST"]
    for col, text in enumerate(header):
        sheet.write(0, col, text)
    date_style = xlwt.easyxf(num_format_str="DD-MM-YYYY")
    values: list[Any] = ["27ZZZCA0001A1Z4", "INV-9", datetime(2026, 11, 4), 1000, 90, 90]
    for col, value in enumerate(values):
        sheet.write(
            1, col, value, date_style if isinstance(value, datetime) else xlwt.Style.default_style
        )
    buffer = io.BytesIO()
    book.save(buffer)
    body = upload(run_id, "register.xls", buffer.getvalue()).json()
    assert body["status"] == "PARSED", body
    assert body["report"]["counts"]["invoices"] == 1
    assert body["sheet_name"] == "Purchases"


def test_buyer_used_in_tests_is_valid() -> None:
    assert BUYER.startswith("27ZZZ")
