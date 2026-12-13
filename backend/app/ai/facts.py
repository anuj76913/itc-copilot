"""Per-row facts sent to the AI (arch 8.6, 8.10; edge cases AI-01, AI-08, AI-16, AI-19).

Only these fields ever leave the system: supplier name, GSTINs, invoice numbers, dates,
amounts, flags and pre-computed differences. Text fields are cleaned and capped, and text
that reads like instructions to an AI is withheld (prompt-injection defence).
"""

import re
from datetime import date
from typing import Any

from app.importers.values import clean_text

NAME_CAP = 100
NUMBER_CAP = 30
REASON_CAP = 100
WITHHELD = "(name withheld: it looks like an instruction)"

_INSTRUCTION_LIKE = re.compile(
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|rule|prompt|above|previous)"
    r"|\b(system|developer|assistant)\s*(prompt|message|:)"
    r"|\byou are (now|an?|the)\b"
    r"|\bsuggest(ed)?\s*(action)?\s*[:=]?\s*(accept|reject|pending|defer)\b"
    r"|<\s*/?\s*(system|instructions?)\s*>",
    re.IGNORECASE,
)

# Exactly these keys may appear in the payload (tested, AI-19).
TOP_LEVEL_KEYS = frozenset(
    {
        "mismatch_type",
        "issues",
        "info",
        "rule_action",
        "allowed_actions",
        "books",
        "portal",
        "candidates",
        "differences",
        "portal_lower",
        "portal_reason",
        "hint",
    }
)
INVOICE_KEYS = frozenset(
    {
        "supplier_name",
        "supplier_gstin",
        "invoice_no",
        "date",
        "doc_type",
        "taxable_value",
        "igst",
        "cgst",
        "sgst",
        "cess",
        "total_tax",
        "implied_rate_pct",
        "itc_available",
        "reverse_charge",
        "portal_section",
    }
)


def looks_like_instruction(text: str) -> bool:
    return bool(_INSTRUCTION_LIKE.search(text))


def safe_text(value: Any, cap: int) -> str | None:
    text = clean_text(value)
    if not text:
        return None
    if looks_like_instruction(text):
        return WITHHELD
    return text[:cap]


def _date(value: Any) -> str:
    if isinstance(value, date):
        return value.strftime("%d-%m-%Y")
    text = str(value)[:10]
    year, month, day = text.split("-")
    return f"{day}-{month}-{year}"


def _money(value: Any) -> str:
    return f"{float(value):.2f}" if value is not None else "0.00"


def _invoice(inv: dict[str, Any], side: str) -> dict[str, Any]:
    taxable = float(inv["taxable_value"])
    total = float(inv["total_tax"])
    out: dict[str, Any] = {
        "supplier_name": safe_text(inv.get("supplier_name"), NAME_CAP),
        "supplier_gstin": safe_text(inv.get("supplier_gstin"), 15),
        "invoice_no": safe_text(inv.get("invoice_no_raw"), NUMBER_CAP),
        "date": _date(inv["invoice_date"]),
        "doc_type": inv.get("doc_type"),
        "taxable_value": _money(inv["taxable_value"]),
        "igst": _money(inv["igst"]),
        "cgst": _money(inv["cgst"]),
        "sgst": _money(inv["sgst"]),
        "cess": _money(inv["cess"]),
        "total_tax": _money(inv["total_tax"]),
        "implied_rate_pct": f"{abs(total / taxable * 100):.2f}" if taxable else None,
    }
    if side == "PORTAL":
        out["itc_available"] = bool(inv.get("itc_available", True))
        out["reverse_charge"] = bool(inv.get("reverse_charge", False))
        out["portal_section"] = inv.get("portal_section")
    return out


def build_facts(row: dict[str, Any], hint_other: dict[str, Any] | None = None) -> dict[str, Any]:
    """``row`` is a serialised row (MatchingService._serialise, detailed); ``hint_other``
    is the serialised row on the other side of a hint, if any."""
    facts = row.get("facts") or {}
    portal_reason = next(
        (i.get("itc_unavailable_reason") for i in row["portal"] if i.get("itc_unavailable_reason")),
        None,
    )
    hint = None
    if row.get("hint") and hint_other:
        other = (hint_other.get("portal") or hint_other.get("books") or [{}])[0]
        hint = {
            "type": row["hint"]["hint_type"],
            "other_invoice_no": safe_text(other.get("invoice_no_raw"), NUMBER_CAP),
            "other_gstin": safe_text(other.get("supplier_gstin"), 15),
        }
    return {
        "mismatch_type": row["type"],
        "issues": list(row.get("issues", [])),
        "info": list(row.get("info", [])),
        "rule_action": row["rule_action"],
        "allowed_actions": list(row.get("allowed_actions", [])),
        "books": [_invoice(i, "BOOKS") for i in row.get("books", [])],
        "portal": [_invoice(i, "PORTAL") for i in row.get("portal", [])],
        "candidates": [_invoice(i, "PORTAL") for i in row.get("candidates", [])],
        "differences": dict(facts.get("differences") or {}),
        "portal_lower": facts.get("portal_lower"),
        "portal_reason": safe_text(portal_reason, REASON_CAP),
        "hint": hint,
    }
