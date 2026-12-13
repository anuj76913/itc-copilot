import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.common.gstin import build_gstin
from app.importers.canonical import RunContext
from app.importers.files import FileRejected
from app.importers.portal import GSTR2BJsonParser

BUYER = build_gstin("27", "ZZZCB0001B")
S1 = build_gstin("27", "ZZZCA0001A")
CTX = RunContext(BUYER, (2026, 11), date(2026, 12, 12))


def doc(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "inum": "INV-1",
        "dt": "04-11-2026",
        "val": 1180,
        "typ": "R",
        "pos": "27",
        "rev": "N",
        "itcavl": "Y",
        "rsn": "",
        "items": [{"num": 1, "rt": 18, "txval": 1000, "igst": 0, "cgst": 90, "sgst": 90}],
    }
    return base | extra


def gstr2b(docdata: dict[str, Any], gstin: str = BUYER, period: str = "112026") -> bytes:
    return json.dumps({"data": {"gstin": gstin, "rtnprd": period, "docdata": docdata}}).encode()


def parse(docdata: dict[str, Any], **kw: Any) -> Any:
    return GSTR2BJsonParser().parse(gstr2b(docdata, **kw), CTX)


def test_b2b_invoice() -> None:
    result = parse({"b2b": [{"ctin": S1, "trdnm": "Alpha", "inv": [doc()]}]})
    invoice = result.invoices[0]
    assert invoice.source == "PORTAL"
    assert invoice.portal_section == "B2B"
    assert invoice.source_row_ref == "b2b/0/inv/0"
    assert invoice.taxable_value == Decimal("1000.00")
    assert invoice.total_tax == Decimal("180.00")
    assert result.sections == {"b2b": 1}


def test_items_are_summed() -> None:
    items = [
        {"txval": 600, "cgst": 54, "sgst": 54},
        {"txval": 400, "cgst": 36, "sgst": 36},
    ]
    result = parse({"b2b": [{"ctin": S1, "inv": [doc(items=items)]}]})
    assert result.invoices[0].taxable_value == Decimal("1000.00")


def test_values_on_document_when_no_items() -> None:
    plain = doc(items=[], txval=500, cgst=45, sgst=45)
    assert parse({"b2b": [{"ctin": S1, "inv": [plain]}]}).invoices[0].total_tax == Decimal("90")


def test_flags_rcm_and_itc_not_available() -> None:  # DOC-07, DOC-08
    docs = [doc(rev="Y"), doc(inum="INV-2", itcavl="N", rsn="POS")]
    result = parse({"b2b": [{"ctin": S1, "inv": docs}]})
    rcm, blocked = result.invoices
    assert rcm.reverse_charge is True
    assert blocked.itc_available is False
    assert blocked.itc_unavailable_reason == "POS"


def test_credit_note_negative_and_debit_note() -> None:
    notes = [
        doc(inum=None, ntnum="CN-1", typ="C"),
        doc(inum=None, ntnum="DN-1", typ="D"),
    ]
    result = parse({"cdnr": [{"ctin": S1, "nt": notes}]})
    credit, debit = result.invoices
    assert credit.doc_type == "CREDIT_NOTE"
    assert credit.taxable_value == Decimal("-1000.00")
    assert credit.source_row_ref == "cdnr/0/nt/0"
    assert debit.doc_type == "DEBIT_NOTE"
    assert debit.taxable_value == Decimal("1000.00")


def test_amendment_keeps_original_reference() -> None:  # DOC-05
    amended = doc(oinum="INV-1", oidt="20-10-2026", dt="20-10-2026")
    invoice = parse({"b2ba": [{"ctin": S1, "inv": [amended]}]}).invoices[0]
    assert invoice.portal_section == "B2BA"
    assert invoice.amends_invoice_no == "INV-1"
    assert invoice.amends_invoice_date == date(2026, 10, 20)


def test_impg_is_stored_as_not_applicable_and_isd_counted() -> None:  # DOC-09, DOC-10
    impg = {"boenum": "BOE-1", "boedt": "14-11-2026", "txval": 300000, "igst": 54000}
    result = parse({"impg": [impg], "isd": [{"docnum": "ISD-1"}], "b2b": []})
    assert result.invoices[0].not_applicable_reason == "IMPORT_OF_GOODS"
    assert result.not_reconciled == {"impg": 1, "isd": 1}


def test_zero_tax_record_not_applicable() -> None:
    zero = doc(items=[{"txval": 1000}])
    assert parse({"b2b": [{"ctin": S1, "inv": [zero]}]}).invoices[0].not_applicable_reason == (
        "ZERO_TAX"
    )


def test_other_gstin_rejected() -> None:  # IMP-18
    with pytest.raises(FileRejected) as exc:
        parse({"b2b": []}, gstin=build_gstin("29", "ZZZCB0001B"))
    assert exc.value.code == "PORTAL_OTHER_GSTIN"


def test_other_period_rejected() -> None:  # IMP-17
    with pytest.raises(FileRejected) as exc:
        parse({"b2b": []}, period="102026")
    assert exc.value.code == "PORTAL_OTHER_PERIOD"
    assert "2026-10" in exc.value.message


@pytest.mark.parametrize(
    "docdata",
    [
        {"b2b": [{"ctin": "BADGSTIN", "inv": [doc()]}]},
        {"b2b": [{"ctin": S1, "inv": [doc(dt="31-31-2026")]}]},
        {"b2b": [{"ctin": S1, "inv": [doc(val="lots")]}]},
        {"b2b": [{"ctin": S1, "inv": [doc(inum=None)]}]},
        {"b2b": [{"ctin": S1, "inv": ["not an object"]}]},
        {"cdnr": [{"ctin": S1, "nt": [doc(ntnum="CN", typ="X")]}]},
        {"b2b": "not a list"},
    ],
)
def test_any_bad_record_rejects_whole_file(docdata: dict[str, Any]) -> None:  # IMP-19
    with pytest.raises(FileRejected) as exc:
        parse(docdata)
    assert exc.value.code == "PORTAL_INVALID"
    assert "Nothing was imported" in exc.value.message


@pytest.mark.parametrize("data", [b"{not json", b"\xff\xfe\x00", b'{"other": 1}', b"[]"])
def test_damaged_or_foreign_json(data: bytes) -> None:
    with pytest.raises(FileRejected) as exc:
        GSTR2BJsonParser().parse(data, CTX)
    assert exc.value.code == "PORTAL_INVALID"
