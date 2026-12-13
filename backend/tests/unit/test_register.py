"""Row parsing and validation: arch 6.1 row-validation table (VAL-*) and mapping options."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.common.gstin import build_gstin
from app.importers.canonical import RunContext
from app.importers.files import FileRejected
from app.importers.mapping import auto_map, headers_of
from app.importers.register import RegisterResult, parse_register
from app.importers.table import Table

BUYER = build_gstin("27", "ZZZCB0001B")
S1 = build_gstin("27", "ZZZCA0001A")  # intra-state
S4 = build_gstin("24", "ZZZCA0004A")  # inter-state
CTX = RunContext(BUYER, (2026, 11), date(2026, 12, 12))
HEADER = ["Supplier GSTIN", "Invoice No", "Invoice Date", "Doc Type", "Taxable Value",
          "IGST", "CGST", "SGST"]  # fmt: skip


def row(
    gstin: str = S1,
    number: str = "INV-1",
    when: str = "04-11-2026",
    doc: str = "Invoice",
    taxable: Any = "1000",
    igst: Any = "0",
    cgst: Any = "90",
    sgst: Any = "90",
) -> list[Any]:
    return [gstin, number, when, doc, taxable, igst, cgst, sgst]


def parse(
    rows: list[list[Any]],
    header: list[str] = HEADER,
    options: dict[str, Any] | None = None,
    mapping: dict[str, str] | None = None,
    max_rows: int = 1000,
) -> RegisterResult:
    table = Table([header, *rows], list(range(1, len(rows) + 2)), "line:", frozenset())
    return parse_register(
        table, 0, mapping or auto_map(headers_of(table, 0)), options or {}, CTX, max_rows
    )


def reasons(result: RegisterResult) -> list[str]:
    return [i.reason for i in result.invalid]


def codes(result: RegisterResult) -> list[str]:
    return [w["code"] for w in result.warnings]


def test_valid_row_becomes_canonical_invoice() -> None:
    result = parse([row()])
    invoice = result.invoices[0]
    assert invoice.supplier_gstin == S1
    assert invoice.supplier_pan == "ZZZCA0001A"
    assert invoice.financial_year == "2026-27"
    assert invoice.total_tax == Decimal("180.00")
    assert invoice.value == Decimal("1180.00")
    assert invoice.source_row_ref == "line:2"
    assert result.warnings == []


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (row(gstin=S1[:14] + ("0" if S1[14] != "0" else "1")), "GSTIN_INVALID"),  # VAL-01
        (row(gstin=BUYER), "SUPPLIER_IS_BUYER"),  # VAL-04
        (row(number=""), "INVOICE_NO_MISSING"),  # VAL-05
        (row(number="X" * 101), "INVOICE_NO_TOO_LONG"),
        (row(number="INV-"), "INVOICE_NO_UNUSABLE"),  # NRM-05
        (row(when="31-02-2026"), "DATE_INVALID"),
        (row(when=""), "DATE_MISSING"),
        (row(taxable="abc"), "AMOUNT_INVALID"),
        (row(taxable=""), "TAXABLE_VALUE_MISSING"),
        (row(cgst="#N/A"), "EXCEL_ERROR_CELL"),
        (row(number="N" * 1001), "CELL_TOO_LONG"),
    ],
)
def test_invalid_rows(bad: list[Any], reason: str) -> None:
    result = parse([bad])
    assert reasons(result) == [reason]
    assert result.invoices == []
    assert result.invalid[0].values["invoice_no"] is not None


def test_gstin_cleanup_lower_case_and_spaces() -> None:  # VAL-02
    result = parse([row(gstin=f" {S1[:2]} {S1[2:].lower()} ")])
    assert result.invoices[0].supplier_gstin == S1


def test_missing_supplier_gstin_is_not_applicable_not_error() -> None:  # VAL-03, DOC-11
    result = parse([row(gstin="", cgst="0", sgst="0")])
    assert result.invalid == []
    assert result.invoices[0].not_applicable_reason == "UNREGISTERED_SUPPLIER"


@pytest.mark.parametrize(
    ("bad", "code"),
    [
        (row(number="INV#2026/NOV/000045"), "INVOICE_NO_FORMAT"),  # VAL-06
        (row(when="20-12-2026"), "DATE_IN_FUTURE"),  # VAL-07
        (row(when="02-12-2026"), "DATE_AFTER_PERIOD"),
        (row(when="15-01-2025"), "DATE_BEFORE_PREVIOUS_FY"),  # VAL-08
        (row(igst="90"), "IGST_AND_CGST_SGST"),  # VAL-10
        (row(taxable="-1000"), "NEGATIVE_ON_INVOICE"),  # VAL-11
        (row(sgst="80"), "CGST_SGST_UNEQUAL"),  # VAL-12
        (row(cgst="0", sgst="0"), "ZERO_TAX"),  # VAL-13
        (row(when="11/03/2026"), "AMBIGUOUS_DATE"),  # IMP-11
    ],
)
def test_warnings(bad: list[Any], code: str) -> None:
    result = parse([bad])
    assert result.invalid == []
    assert code in codes(result)


def test_previous_fy_invoice_without_warning() -> None:
    # March 2026 is FY 2025-26, the year before the run's FY: allowed without warning.
    assert "DATE_BEFORE_PREVIOUS_FY" not in codes(parse([row(when="28-03-2026")]))


def test_zero_tax_is_not_applicable() -> None:
    assert parse([row(cgst="0", sgst="0")]).invoices[0].not_applicable_reason == "ZERO_TAX"


def test_total_tax_column_mismatch_warns() -> None:  # VAL-09
    header = [*HEADER, "Total Tax"]
    result = parse([[*row(), "200"]], header=header)
    assert "TAX_TOTAL_MISMATCH" in codes(result)


def test_credit_note_amounts_become_negative() -> None:
    result = parse([row(doc="Credit Note", taxable="500", cgst="45", sgst="45")])
    invoice = result.invoices[0]
    assert invoice.doc_type == "CREDIT_NOTE"
    assert (invoice.taxable_value, invoice.cgst, invoice.sgst) == (
        Decimal("-500.00"),
        Decimal("-45.00"),
        Decimal("-45.00"),
    )
    assert "NEGATIVE_ON_INVOICE" not in codes(result)


def test_debit_note() -> None:
    assert parse([row(doc="Debit Note")]).invoices[0].doc_type == "DEBIT_NOTE"


def test_blank_and_total_rows_are_skipped() -> None:  # IMP-04
    rows = [
        row(),
        [None] * 8,
        ["", "", "", "Grand Total", "1000", "0", "90", "90"],
        ["", "", "", "", "1000", "0", "90", "90"],  # subtotal: no GSTIN, number or date
    ]
    result = parse(rows)
    assert [(s["ref"], s["reason"]) for s in result.skipped] == [
        ("line:3", "BLANK_ROW"),
        ("line:4", "TOTAL_ROW"),
        ("line:5", "TOTAL_ROW"),
    ]
    assert len(result.invoices) == 1


def test_title_rows_above_header() -> None:
    table = Table([["Demo"], [], HEADER, row()], [1, 2, 3, 4], "S!")
    result = parse_register(table, 2, auto_map(HEADER), {}, CTX, 100)
    assert [s["reason"] for s in result.skipped] == ["TITLE_ROW", "BLANK_ROW"]
    assert result.invoices[0].source_row_ref == "S!4"


def test_buyer_gstin_filter() -> None:  # IMP-24
    header = ["Buyer GSTIN", *HEADER]
    other = build_gstin("29", "ZZZCB0001B")
    result = parse([[BUYER, *row()], [other, *row(number="INV-2")]], header=header)
    assert len(result.invoices) == 1
    assert result.left_out == [{"ref": "line:3", "reason": "OTHER_BUYER_GSTIN"}]


def test_total_tax_only_mode() -> None:  # IMP-21
    header = ["Supplier GSTIN", "Invoice No", "Invoice Date", "Taxable Value", "Tax Amount"]
    result = parse([[S1, "INV-1", "04-11-2026", "1000", "180"]], header=header)
    invoice = result.invoices[0]
    assert invoice.tax_heads_known is False
    assert (invoice.cgst, invoice.sgst) == (Decimal("90.00"), Decimal("90.00"))
    assert result.notes and "tax-head checks are skipped" in result.notes[0]


def test_rate_only_mode_computes_tax() -> None:  # IMP-22
    header = ["Supplier GSTIN", "Invoice No", "Invoice Date", "Taxable Value", "GST Rate"]
    result = parse(
        [[S1, "INV-1", "04-11-2026", "1000", "18%"], [S4, "INV-2", "04-11-2026", "1000", "18"]],
        header=header,
    )
    intra, inter = result.invoices
    assert (intra.cgst, intra.sgst, intra.igst) == (Decimal("90.00"), Decimal("90.00"), 0)
    assert inter.igst == Decimal("180.00")
    assert intra.tax_computed and "TAX_COMPUTED" in intra.warnings


def test_combined_cgst_sgst_column_is_split() -> None:  # IMP-23
    header = ["Supplier GSTIN", "Invoice No", "Invoice Date", "Taxable Value", "CGST+SGST"]
    result = parse([[S1, "INV-1", "04-11-2026", "1000", "180.01"]], header=header)
    invoice = result.invoices[0]
    assert invoice.cgst + invoice.sgst == Decimal("180.01")
    assert "split equally" in result.notes[0]


def test_line_level_grouping() -> None:  # IMP-26
    rows = [row(taxable="600", cgst="54", sgst="54"), row(taxable="400", cgst="36", sgst="36")]
    result = parse(rows, options={"group_lines": True})
    assert len(result.invoices) == 1
    assert result.invoices[0].taxable_value == Decimal("1000.00")
    assert result.invoices[0].source_row_ref == "line:2,line:3"
    assert len(parse(rows).invoices) == 2


def test_hidden_row_warns() -> None:  # IMP-06
    table = Table([HEADER, row()], [1, 2], "S!", frozenset({2}))
    result = parse_register(table, 0, auto_map(HEADER), {}, CTX, 100)
    assert "HIDDEN_ROW" in result.invoices[0].warnings


def test_too_many_rows() -> None:  # IMP-14
    with pytest.raises(FileRejected) as exc:
        parse([row(number=f"INV-{i}") for i in range(3)], max_rows=2)
    assert exc.value.code == "TOO_MANY_ROWS"
