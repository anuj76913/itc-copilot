"""GSTR-2B / IMS JSON parsing (arch 6.1 "GSTR-2B / IMS JSON"; docs/gstr2b-sample-format.md).

The parser is all-or-nothing: any structural problem rejects the whole file (IMP-19).
Edge cases: IMP-17/18 (period and buyer checks), IMP-20 (sections), DOC-05/07/08/09/10.
"""

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from app.common.gstin import clean_gstin, is_valid_gstin
from app.importers.canonical import ZERO, CanonicalInvoice, RunContext
from app.importers.files import FileRejected
from app.importers.values import CellError, clean_text, parse_amount, parse_date

MAX_TEXT = 1_000
RECONCILED_SECTIONS = ("b2b", "b2ba", "cdnr", "cdnra")
# Every key this parser reads (kept in step with the code; scripts/check_gstr2b.py uses it to
# show which keys of a real download are ignored, decision D3).
KEYS_READ = frozenset(
    {
        "data",
        "gstin",
        "rtnprd",
        "docdata",
        "impg",
        *RECONCILED_SECTIONS,
        "ctin",
        "trdnm",
        "inv",
        "nt",
        "inum",
        "ntnum",
        "dt",
        "val",
        "typ",
        "rev",
        "itcavl",
        "rsn",
        "oinum",
        "oidt",
        "ontnum",
        "ontdt",
        "items",
        "txval",
        "igst",
        "cgst",
        "sgst",
        "cess",
        "boenum",
        "boedt",
    }
)


@dataclass
class PortalResult:
    invoices: list[CanonicalInvoice]
    period: str
    buyer_gstin: str
    sections: dict[str, int] = field(default_factory=dict)
    not_reconciled: dict[str, int] = field(default_factory=dict)


class PortalParser(Protocol):
    def parse(self, data: bytes, ctx: RunContext) -> PortalResult: ...


class _Bad(Exception):
    def __init__(self, path: str, problem: str) -> None:
        super().__init__(f"{path}: {problem}")
        self.path = path
        self.problem = problem


def _text(obj: dict[str, Any], key: str, path: str, required: bool = True) -> str:
    value = obj.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise _Bad(f"{path}/{key}", "missing")
        return ""
    if not isinstance(value, str | int | float):
        raise _Bad(f"{path}/{key}", "not text")
    text = clean_text(value)
    if len(text) > MAX_TEXT:
        raise _Bad(f"{path}/{key}", "too long")
    return text


def _date(obj: dict[str, Any], key: str, path: str) -> date:
    try:
        parsed = parse_date(_text(obj, key, path))
    except CellError as exc:
        raise _Bad(f"{path}/{key}", "not a date") from exc
    if parsed is None:
        raise _Bad(f"{path}/{key}", "missing")
    return parsed.value


def _amount(obj: dict[str, Any], key: str, path: str) -> Decimal:
    value = obj.get(key)
    if value is None:
        return ZERO
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise _Bad(f"{path}/{key}", "not a number")
    try:
        return parse_amount(value) or ZERO
    except CellError as exc:
        raise _Bad(f"{path}/{key}", "not a number") from exc


def _list(obj: dict[str, Any], key: str, path: str) -> list[Any]:
    value = obj.get(key, [])
    if not isinstance(value, list):
        raise _Bad(f"{path}/{key}", "not a list")
    return value


def _dict(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _Bad(path, "not an object")
    return value


def _taxes(doc: dict[str, Any], path: str) -> tuple[Decimal, ...]:
    """Sum item-level values; fall back to values on the document itself (D3)."""
    items = _list(doc, "items", path)
    source = [
        (_dict(item, f"{path}/items/{i}"), f"{path}/items/{i}") for i, item in enumerate(items)
    ]
    if not source:
        source = [(doc, path)]
    totals = [ZERO] * 5
    for item, item_path in source:
        for i, key in enumerate(("txval", "igst", "cgst", "sgst", "cess")):
            totals[i] += _amount(item, key, item_path)
    return tuple(totals)


class GSTR2BJsonParser:
    def parse(self, data: bytes, ctx: RunContext) -> PortalResult:
        try:
            document = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FileRejected(
                "PORTAL_INVALID", "The GSTR-2B file is damaged. Download it again."
            ) from exc
        try:
            return self._parse(document, ctx)
        except _Bad as exc:
            raise FileRejected(
                "PORTAL_INVALID",
                f"The GSTR-2B file has an unexpected format at {exc.path} ({exc.problem}). "
                "Nothing was imported.",
            ) from exc

    def _parse(self, document: Any, ctx: RunContext) -> PortalResult:
        root = _dict(_dict(document, "").get("data"), "data")
        buyer = clean_gstin(_text(root, "gstin", "data"))
        period_raw = _text(root, "rtnprd", "data")
        if len(period_raw) != 6 or not period_raw.isdigit():
            raise _Bad("data/rtnprd", "not MMYYYY")
        period = f"{period_raw[2:]}-{period_raw[:2]}"
        if buyer != ctx.buyer_gstin:
            raise FileRejected(
                "PORTAL_OTHER_GSTIN",
                "This GSTR-2B belongs to another GSTIN. "
                f"It is for {buyer[:2]}…{buyer[-3:]}, the run is for "
                f"{ctx.buyer_gstin[:2]}…{ctx.buyer_gstin[-3:]}.",
            )
        if period != ctx.period_text:
            raise FileRejected(
                "PORTAL_OTHER_PERIOD",
                f"This GSTR-2B is for {period}, but the run is for {ctx.period_text}. "
                "Check the period or create a run for that month.",
            )
        docdata = _dict(root.get("docdata"), "data/docdata")
        result = PortalResult([], period, buyer)
        for section, entries in docdata.items():
            if not isinstance(entries, list):
                raise _Bad(f"{section}", "not a list")
            if section in RECONCILED_SECTIONS:
                parsed = self._supplier_section(section, entries, ctx)
                result.invoices += parsed
                result.sections[section] = len(parsed)
            elif section == "impg":
                parsed = [self._impg(_dict(e, f"impg/{i}"), i, ctx) for i, e in enumerate(entries)]
                result.invoices += parsed
                result.sections[section] = len(parsed)
                if parsed:
                    result.not_reconciled[section] = len(parsed)
            elif entries:
                result.not_reconciled[section] = len(entries)
        return result

    def _supplier_section(
        self, section: str, groups: list[Any], ctx: RunContext
    ) -> list[CanonicalInvoice]:
        is_note = section in ("cdnr", "cdnra")
        list_name = "nt" if is_note else "inv"
        number_key = "ntnum" if is_note else "inum"
        invoices = []
        for gi, group_raw in enumerate(groups):
            group_path = f"{section}/{gi}"
            group = _dict(group_raw, group_path)
            ctin = clean_gstin(_text(group, "ctin", group_path))
            if not is_valid_gstin(ctin):
                raise _Bad(f"{group_path}/ctin", "not a valid GSTIN")
            name = _text(group, "trdnm", group_path, required=False)[:300] or None
            for di, doc_raw in enumerate(_list(group, list_name, group_path)):
                path = f"{group_path}/{list_name}/{di}"
                doc = _dict(doc_raw, path)
                doc_type = "INVOICE"
                if is_note:
                    note_type = _text(doc, "typ", path).upper()
                    if note_type not in ("C", "D"):
                        raise _Bad(f"{path}/typ", "not C or D")
                    doc_type = "CREDIT_NOTE" if note_type == "C" else "DEBIT_NOTE"
                taxable, igst, cgst, sgst, cess = _taxes(doc, path)
                value = _amount(doc, "val", path) if "val" in doc else None
                if doc_type == "CREDIT_NOTE":
                    taxable, igst, cgst, sgst, cess = (
                        -abs(v) for v in (taxable, igst, cgst, sgst, cess)
                    )
                    value = -abs(value) if value is not None else None
                amends_no = amends_dt = None
                if section == "b2ba":
                    amends_no = _text(doc, "oinum", path)
                    amends_dt = _date(doc, "oidt", path)
                elif section == "cdnra":
                    amends_no = _text(doc, "ontnum", path)
                    amends_dt = _date(doc, "ontdt", path)
                itc_available = _text(doc, "itcavl", path, required=False).upper() != "N"
                invoice = CanonicalInvoice(
                    source="PORTAL",
                    buyer_gstin=ctx.buyer_gstin,
                    supplier_gstin=ctin,
                    supplier_name=name,
                    invoice_no_raw=_text(doc, number_key, path)[:100],
                    invoice_date=_date(doc, "dt", path),
                    doc_type=doc_type,
                    taxable_value=taxable,
                    igst=igst,
                    cgst=cgst,
                    sgst=sgst,
                    cess=cess,
                    invoice_value=value,
                    source_row_ref=path,
                    portal_section=section.upper(),
                    amends_invoice_no=amends_no,
                    amends_invoice_date=amends_dt,
                    reverse_charge=_text(doc, "rev", path, required=False).upper() == "Y",
                    itc_available=itc_available,
                    itc_unavailable_reason=(
                        None if itc_available else _text(doc, "rsn", path, required=False) or None
                    ),
                )
                if invoice.total_tax == 0:
                    invoice.not_applicable_reason = "ZERO_TAX"
                invoices.append(invoice)
        return invoices

    def _impg(self, entry: dict[str, Any], index: int, ctx: RunContext) -> CanonicalInvoice:
        path = f"impg/{index}"
        return CanonicalInvoice(
            source="PORTAL",
            buyer_gstin=ctx.buyer_gstin,
            supplier_gstin=None,
            supplier_name=None,
            invoice_no_raw=_text(entry, "boenum", path)[:100],
            invoice_date=_date(entry, "boedt", path),
            doc_type="INVOICE",
            taxable_value=_amount(entry, "txval", path),
            igst=_amount(entry, "igst", path),
            cess=_amount(entry, "cess", path),
            source_row_ref=path,
            portal_section="IMPG",
            not_applicable_reason="IMPORT_OF_GOODS",
        )
