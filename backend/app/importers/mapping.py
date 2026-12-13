"""Header detection and column mapping for Purchase Registers (arch 6.1; IMP-03, IMP-21-24)."""

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from app.importers.table import Table
from app.importers.values import clean_text, is_blank


@dataclass(frozen=True)
class FieldSpec:
    label: str
    required: bool
    synonyms: tuple[str, ...]  # normalised header texts, in priority order


# Order matters: a header is used by at most one field, first come first served.
FIELDS: dict[str, FieldSpec] = {
    "buyer_gstin": FieldSpec(
        "Buyer GSTIN",
        False,
        ("buyergstin", "recipientgstin", "companygstin", "ourgstin", "gstinofrecipient"),
    ),
    "supplier_gstin": FieldSpec(
        "Supplier GSTIN",
        True,
        (
            "suppliergstin",
            "partygstin",
            "vendorgstin",
            "gstinofsupplier",
            "suppliergstinuin",
            "partygstinuin",
            "gstinuin",
            "ctin",
            "gstin",
        ),
    ),
    "supplier_name": FieldSpec(
        "Supplier name",
        False,
        (
            "suppliername",
            "partyname",
            "vendorname",
            "tradename",
            "nameofsupplier",
            "particulars",
            "supplier",
            "party",
            "vendor",
        ),
    ),
    "invoice_no": FieldSpec(
        "Invoice number",
        True,
        (
            "supplierinvoiceno",
            "supplierinvoicenumber",
            "invoiceno",
            "invoicenumber",
            "invno",
            "billno",
            "billnumber",
            "reference",
            "referenceno",
            "refno",
            "documentno",
            "docno",
            "voucherno",
        ),
    ),
    "invoice_date": FieldSpec(
        "Invoice date",
        True,
        (
            "supplierinvoicedate",
            "invoicedate",
            "invdate",
            "billdate",
            "docdate",
            "documentdate",
            "date",
            "voucherdate",
        ),
    ),
    "doc_type": FieldSpec(
        "Document type",
        False,
        ("doctype", "documenttype", "vouchertype", "transactiontype", "type"),
    ),
    "taxable_value": FieldSpec(
        "Taxable value",
        True,
        ("taxablevalue", "taxableamount", "baseamount", "assessablevalue", "taxable"),
    ),
    "igst": FieldSpec("IGST", False, ("igst", "igstamount", "igstamt", "integratedtax")),
    "cgst": FieldSpec("CGST", False, ("cgst", "cgstamount", "cgstamt", "centraltax")),
    "sgst": FieldSpec(
        "SGST", False, ("sgst", "sgstamount", "sgstamt", "statetax", "sgstutgst", "utgst")
    ),
    "cess": FieldSpec("Cess", False, ("cess", "cessamount")),
    "cgst_sgst_combined": FieldSpec(
        "CGST + SGST (one column)", False, ("cgstsgst", "cgstandsgst", "cgstsgstamount")
    ),
    "total_tax": FieldSpec(
        "Total tax", False, ("totaltax", "taxamount", "gstamount", "totalgst", "tax")
    ),
    "tax_rate": FieldSpec("Tax rate (%)", False, ("taxrate", "gstrate", "rateofgst", "rate")),
    "invoice_value": FieldSpec(
        "Invoice value",
        False,
        ("invoicevalue", "grosstotal", "invoiceamount", "totalamount", "billamount", "total"),
    ),
    "reverse_charge": FieldSpec(
        "Reverse charge (Y/N)", False, ("reversecharge", "reversechargeyn", "rcm")
    ),
}

REQUIRED_FIELDS = [name for name, spec in FIELDS.items() if spec.required]
TAX_MODES = ("HEADS", "COMBINED", "TOTAL", "RATE")
HEADER_SCAN_ROWS = 30
MIN_HEADER_SCORE = 3

_SYNONYM_TO_FIELD = {syn: name for name, spec in FIELDS.items() for syn in spec.synonyms}


def norm(header: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", clean_text(header).lower())


def header_score(row: list[Any]) -> int:
    return len({_SYNONYM_TO_FIELD[n] for n in map(norm, row) if n in _SYNONYM_TO_FIELD})


def detect_header(table: Table) -> int | None:
    """Index of the most header-like row in the first rows, or None."""
    best, best_score = None, 0
    for index, row in enumerate(table.rows[:HEADER_SCAN_ROWS]):
        score = header_score(row)
        if score > best_score:
            best, best_score = index, score
    return best if best_score >= MIN_HEADER_SCORE else None


def headers_of(table: Table, header_index: int) -> list[str]:
    row = table.rows[header_index]
    width = max(len(r) for r in table.rows) if table.rows else len(row)
    headers: list[str] = []
    seen: dict[str, int] = {}
    for col in range(width):
        text = clean_text(row[col]) if col < len(row) and not is_blank(row[col]) else ""
        text = text or f"Column {col + 1}"
        if text in seen:
            seen[text] += 1
            text = f"{text} ({seen[text]})"
        else:
            seen[text] = 1
        headers.append(text)
    return headers


def auto_map(headers: list[str]) -> dict[str, str]:
    by_norm: dict[str, str] = {}
    for header in headers:
        by_norm.setdefault(norm(header), header)
    used: set[str] = set()
    mapping: dict[str, str] = {}
    for name, spec in FIELDS.items():
        for synonym in spec.synonyms:
            found = by_norm.get(synonym)
            if found and found not in used:
                mapping[name] = found
                used.add(found)
                break
    return mapping


def resolve_tax_mode(mapping: dict[str, str], requested: str | None = None) -> str | None:
    if requested in TAX_MODES:
        return requested
    if any(f in mapping for f in ("igst", "cgst", "sgst")):
        return "HEADS"
    if "cgst_sgst_combined" in mapping:
        return "COMBINED"
    if "total_tax" in mapping:
        return "TOTAL"
    if "tax_rate" in mapping:
        return "RATE"
    return None


TAX_MODE_FIELDS = {
    "HEADS": ("igst", "cgst", "sgst"),
    "COMBINED": ("cgst_sgst_combined",),
    "TOTAL": ("total_tax",),
    "RATE": ("tax_rate",),
}


def missing_required(mapping: dict[str, str], tax_mode: str | None) -> list[str]:
    missing = [f for f in REQUIRED_FIELDS if f not in mapping]
    if tax_mode is None or not any(f in mapping for f in TAX_MODE_FIELDS[tax_mode]):
        missing.append("tax")
    return missing


def header_signature(headers: list[str]) -> str:
    return hashlib.sha256("|".join(norm(h) for h in headers).encode()).hexdigest()
