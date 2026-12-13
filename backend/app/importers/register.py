"""Turn a Purchase Register table into canonical invoices, with row validation.

Implements arch 6.1 "Purchase Register" and "Row validation":
IMP-04 (total rows), IMP-06 (hidden rows), IMP-21-26 (mapping options),
VAL-01-VAL-13 (row checks).
"""

import re
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.common.gstin import clean_gstin, is_valid_gstin
from app.importers.canonical import ZERO, CanonicalInvoice, RunContext
from app.importers.files import FileRejected
from app.importers.mapping import headers_of, resolve_tax_mode
from app.importers.table import Table
from app.importers.values import (
    CellError,
    clean_text,
    financial_year,
    is_blank,
    is_error,
    money,
    parse_amount,
    parse_date,
    parse_flag,
    parse_rate,
)
from app.matching.normaliser import normalise_invoice_no

MAX_CELL_CHARS = 1_000
TIME_BUDGET_SECONDS = 60.0
_INVOICE_NO_ALLOWED = re.compile(r"^[A-Za-z0-9/\-]{1,16}$")
_AMOUNT_FIELDS = (
    "taxable_value",
    "igst",
    "cgst",
    "sgst",
    "cess",
    "invoice_value",
    "total_tax",
    "cgst_sgst_combined",
)

TAX_MODE_NOTES = {
    "TOTAL": "Only a total tax column was mapped: tax-head checks are skipped for this file.",
    "COMBINED": "CGST and SGST were in one column and have been split equally.",
    "RATE": "Tax amounts were computed from the tax rate column.",
}


@dataclass
class RowIssue:
    ref: str
    reason: str
    reasons: list[str] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)


@dataclass
class RegisterResult:
    invoices: list[CanonicalInvoice]
    skipped: list[dict[str, str]]
    invalid: list[RowIssue]
    left_out: list[dict[str, str]]
    warnings: list[dict[str, str]]
    notes: list[str]
    data_rows: int


def _doc_type(value: Any) -> str:
    text = clean_text(value).lower()
    if "credit" in text:
        return "CREDIT_NOTE"
    if "debit" in text:
        return "DEBIT_NOTE"
    return "INVOICE"


def _display(value: Any) -> str:
    if isinstance(value, date):
        return value.isoformat()
    return clean_text(value)[:100]


def _period_end(period: tuple[int, int]) -> date:
    year, month = period
    return date(year + (month == 12), 1 if month == 12 else month + 1, 1)


class _Row:
    def __init__(self, row: list[Any], columns: dict[str, int]) -> None:
        self.row = row
        self.columns = columns

    def get(self, name: str) -> Any:
        index = self.columns.get(name)
        if index is None or index >= len(self.row):
            return None
        return self.row[index]

    def mapped_values(self) -> dict[str, Any]:
        return {name: self.get(name) for name in self.columns}


def parse_register(
    table: Table,
    header_index: int,
    mapping: dict[str, str],
    options: dict[str, Any],
    ctx: RunContext,
    max_rows: int,
) -> RegisterResult:
    started = time.monotonic()
    headers = headers_of(table, header_index)
    position = {h: i for i, h in enumerate(headers)}
    columns = {name: position[h] for name, h in mapping.items() if h in position}
    tax_mode = resolve_tax_mode(mapping, options.get("tax_mode"))

    skipped: list[dict[str, str]] = []
    invalid: list[RowIssue] = []
    left_out: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    invoices: list[CanonicalInvoice] = []
    notes = [TAX_MODE_NOTES[tax_mode]] if tax_mode in TAX_MODE_NOTES else []

    for index in range(header_index):
        reason = "BLANK_ROW" if all(is_blank(c) for c in table.rows[index]) else "TITLE_ROW"
        skipped.append({"ref": table.ref(index), "reason": reason})

    data_rows = 0
    for index in range(header_index + 1, len(table.rows)):
        if index % 500 == 0 and time.monotonic() - started > TIME_BUDGET_SECONDS:
            raise FileRejected("PARSE_TIMEOUT", "The file took too long to read. Split it.")
        raw = table.rows[index]
        ref = table.ref(index)
        if all(is_blank(c) for c in raw):
            skipped.append({"ref": ref, "reason": "BLANK_ROW"})
            continue
        row = _Row(raw, columns)
        if is_blank(row.get("invoice_no")) and (
            any("total" in clean_text(c).lower() for c in raw if isinstance(c, str))
            or (is_blank(row.get("supplier_gstin")) and is_blank(row.get("invoice_date")))
        ):
            skipped.append({"ref": ref, "reason": "TOTAL_ROW"})
            continue
        data_rows += 1
        if data_rows > max_rows:
            raise FileRejected(
                "TOO_MANY_ROWS", f"The file has more than {max_rows:,} rows. Split it."
            )
        if "buyer_gstin" in columns:
            buyer = clean_gstin(clean_text(row.get("buyer_gstin")))
            if buyer and buyer != ctx.buyer_gstin:
                left_out.append({"ref": ref, "reason": "OTHER_BUYER_GSTIN"})
                continue
        result = _parse_row(row, ref, tax_mode, ctx)
        if isinstance(result, RowIssue):
            invalid.append(result)
            continue
        if table.numbers[index] in table.hidden:
            result.warnings.append("HIDDEN_ROW")
        invoices.append(result)

    if options.get("group_lines"):
        invoices = _group_lines(invoices)
    for invoice in invoices:
        warnings += [{"ref": invoice.source_row_ref, "code": w} for w in invoice.warnings]
    return RegisterResult(invoices, skipped, invalid, left_out, warnings, notes, data_rows)


def _parse_row(
    row: _Row, ref: str, tax_mode: str | None, ctx: RunContext
) -> CanonicalInvoice | RowIssue:
    errors: list[str] = []
    warnings: list[str] = []

    def fail() -> RowIssue:
        unique = list(OrderedDict.fromkeys(errors))
        values = {k: _display(v) for k, v in row.mapped_values().items()}
        return RowIssue(ref, unique[0], unique, values)

    values = row.mapped_values()
    if any(isinstance(v, str) and len(v) > MAX_CELL_CHARS for v in values.values()):
        errors.append("CELL_TOO_LONG")
        return fail()
    if any(is_error(v) for v in values.values()):
        errors.append("EXCEL_ERROR_CELL")

    gstin = clean_gstin(clean_text(row.get("supplier_gstin"))) or None
    if gstin is not None:
        if not is_valid_gstin(gstin):
            errors.append("GSTIN_INVALID")
        elif gstin == ctx.buyer_gstin:
            errors.append("SUPPLIER_IS_BUYER")

    invoice_no = clean_text(row.get("invoice_no"))
    if not invoice_no:
        errors.append("INVOICE_NO_MISSING")
    elif len(invoice_no) > 100:
        errors.append("INVOICE_NO_TOO_LONG")
    elif normalise_invoice_no(invoice_no) is None:
        errors.append("INVOICE_NO_UNUSABLE")  # NRM-05: e.g. "INV" or "---"
    elif not _INVOICE_NO_ALLOWED.match(invoice_no):
        warnings.append("INVOICE_NO_FORMAT")

    invoice_date: date | None = None
    try:
        parsed = parse_date(row.get("invoice_date"), ctx.period)
        if parsed is None:
            errors.append("DATE_MISSING")
        else:
            invoice_date = parsed.value
            if parsed.ambiguous:
                warnings.append("AMBIGUOUS_DATE")
    except CellError as exc:
        errors.append(exc.code)

    amounts: dict[str, Decimal | None] = {}
    for name in _AMOUNT_FIELDS:
        try:
            amounts[name] = parse_amount(row.get(name))
        except CellError as exc:
            errors.append(exc.code)
    rate: Decimal | None = None
    if tax_mode == "RATE":
        try:
            rate = parse_rate(row.get("tax_rate"))
        except CellError as exc:
            errors.append(exc.code)
    if amounts.get("taxable_value") is None and "AMOUNT_INVALID" not in errors:
        errors.append("TAXABLE_VALUE_MISSING")

    if errors:
        return fail()
    if invoice_date is None:  # pragma: no cover - DATE_MISSING is an error above
        return fail()

    taxable = amounts["taxable_value"] or ZERO
    igst = amounts.get("igst") or ZERO
    cgst = amounts.get("cgst") or ZERO
    sgst = amounts.get("sgst") or ZERO
    cess = amounts.get("cess") or ZERO
    tax_computed = False
    heads_known = True
    intra_state = gstin is None or gstin[:2] == ctx.buyer_gstin[:2]
    if tax_mode == "COMBINED":
        combined = amounts.get("cgst_sgst_combined") or ZERO
        cgst = money(combined / 2)
        sgst = combined - cgst
    elif tax_mode == "TOTAL":
        heads_known = False
        total = amounts.get("total_tax") or ZERO
        igst, cgst, sgst = (ZERO, ZERO, ZERO)
        if intra_state:
            cgst = money(total / 2)
            sgst = total - cgst
        else:
            igst = total
    elif tax_mode == "RATE" and rate is not None:
        tax_computed = True
        warnings.append("TAX_COMPUTED")
        if intra_state:
            cgst = sgst = money(abs(taxable) * rate / 200)
        else:
            igst = money(abs(taxable) * rate / 100)
    elif (
        tax_mode == "HEADS"
        and amounts.get("total_tax") is not None
        and abs((igst + cgst + sgst + cess) - (amounts["total_tax"] or ZERO)) > Decimal("0.01")
    ):
        warnings.append("TAX_TOTAL_MISMATCH")

    doc_type = _doc_type(row.get("doc_type"))
    invoice_value = amounts.get("invoice_value")
    if doc_type == "CREDIT_NOTE":
        taxable, igst, cgst, sgst, cess = (-abs(v) for v in (taxable, igst, cgst, sgst, cess))
        invoice_value = -abs(invoice_value) if invoice_value is not None else None
    elif any(v < 0 for v in (taxable, igst, cgst, sgst, cess)):
        warnings.append("NEGATIVE_ON_INVOICE")

    if igst != 0 and (cgst != 0 or sgst != 0):
        warnings.append("IGST_AND_CGST_SGST")
    if abs(cgst - sgst) > Decimal("0.05"):
        warnings.append("CGST_SGST_UNEQUAL")
    if invoice_date > ctx.today:
        warnings.append("DATE_IN_FUTURE")
    elif invoice_date >= _period_end(ctx.period):
        warnings.append("DATE_AFTER_PERIOD")
    period_fy_start = int(financial_year(date(ctx.period[0], ctx.period[1], 1))[:4])
    if int(financial_year(invoice_date)[:4]) < period_fy_start - 1:
        warnings.append("DATE_BEFORE_PREVIOUS_FY")

    not_applicable = None
    total_tax = igst + cgst + sgst + cess
    if gstin is None:
        not_applicable = "UNREGISTERED_SUPPLIER"
    elif total_tax == 0:
        not_applicable = "ZERO_TAX"
        warnings.append("ZERO_TAX")

    reverse_charge = bool(parse_flag(row.get("reverse_charge")))
    return CanonicalInvoice(
        source="BOOKS",
        buyer_gstin=ctx.buyer_gstin,
        supplier_gstin=gstin,
        supplier_name=clean_text(row.get("supplier_name"))[:300] or None,
        invoice_no_raw=invoice_no,
        invoice_date=invoice_date,
        doc_type=doc_type,
        taxable_value=taxable,
        igst=igst,
        cgst=cgst,
        sgst=sgst,
        cess=cess,
        invoice_value=invoice_value,
        source_row_ref=ref,
        reverse_charge=reverse_charge,
        tax_computed=tax_computed,
        tax_heads_known=heads_known,
        not_applicable_reason=not_applicable,
        warnings=warnings,
    )


def _group_lines(invoices: list[CanonicalInvoice]) -> list[CanonicalInvoice]:
    """Line-level registers: one invoice per GSTIN + number + date + doc type (IMP-26)."""
    groups: OrderedDict[tuple[Any, ...], list[CanonicalInvoice]] = OrderedDict()
    for inv in invoices:
        key = (inv.supplier_gstin, inv.invoice_no_raw, inv.invoice_date, inv.doc_type)
        groups.setdefault(key, []).append(inv)
    merged: list[CanonicalInvoice] = []
    for lines in groups.values():
        first = lines[0]
        if len(lines) > 1:
            first.taxable_value = sum((x.taxable_value for x in lines), ZERO)
            first.igst = sum((x.igst for x in lines), ZERO)
            first.cgst = sum((x.cgst for x in lines), ZERO)
            first.sgst = sum((x.sgst for x in lines), ZERO)
            first.cess = sum((x.cess for x in lines), ZERO)
            values = [x.invoice_value for x in lines]
            first.invoice_value = (
                sum((v for v in values if v is not None), ZERO)
                if all(v is not None for v in values)
                else None
            )
            first.source_row_ref = ",".join(x.source_row_ref for x in lines)
            first.warnings = list(OrderedDict.fromkeys(w for x in lines for w in x.warnings))
        merged.append(first)
    return merged
