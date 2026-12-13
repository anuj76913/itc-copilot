"""Mismatch classifier (arch 6.4): issues, status, primary type and facts for each group."""

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.matching.engine import Group, MatchConfig
from app.matching.records import MatchRecord
from app.rules.guardrail import (
    INFO_ISSUES,
    PRIMARY_PRIORITY,
    RULE_TABLE_VERSION,
    RULES,
    STATUS_ORDER,
    allowed_actions,
    status_of,
    suggested_action,
)

HUNDRED = Decimal(100)
_ALL_TYPES = frozenset(RULES) - INFO_ISSUES
CENT = Decimal("0.01")


@dataclass
class Issue:
    type: str
    severity: str  # INFO | AMBER | RED | GREY | GREEN
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Classification:
    type: str
    status: str
    rule_action: str
    allowed_actions: list[str]
    issues: list[Issue]
    facts: dict[str, Any]
    taxable_diff: Decimal | None = None
    tax_diff: Decimal | None = None
    portal_lower: bool | None = None

    @property
    def issue_types(self) -> list[str]:
        return [i.type for i in self.issues if i.severity != "INFO"]

    @property
    def info(self) -> list[str]:
        return [i.type for i in self.issues if i.severity == "INFO"]


def _money(value: Decimal) -> str:
    return str(value.quantize(CENT))


def _side_facts(records: list[MatchRecord]) -> dict[str, Any]:
    taxable = sum((r.taxable for r in records), Decimal(0))
    heads = {
        h: sum((getattr(r, h) for r in records), Decimal(0))
        for h in ("igst", "cgst", "sgst", "cess")
    }
    total = sum(heads.values(), Decimal(0))
    rate = (total / taxable * HUNDRED).quantize(CENT) if taxable else None
    return {
        "taxable_value": _money(taxable),
        **{h: _money(v) for h, v in heads.items()},
        "total_tax": _money(total),
        "implied_rate_pct": str(rate) if rate is not None else None,
    }


def _amount_issue(
    taxable_diff: Decimal, tax_diff: Decimal, base: Decimal, cfg: MatchConfig
) -> str | None:
    if abs(taxable_diff) <= cfg.tolerance and abs(tax_diff) <= cfg.tolerance:
        return None
    limit_pct = cfg.small_max_pct
    for diff in (taxable_diff, tax_diff):
        if abs(diff) > cfg.small_max_abs:
            return "AMOUNT_DIFF_BIG"
        if base == 0 or abs(diff) / abs(base) * HUNDRED > limit_pct:
            return "AMOUNT_DIFF_BIG"
    return "AMOUNT_DIFF_SMALL"


def _primary(issue_types: list[str]) -> str:
    if not issue_types:
        return "MATCHED"
    return sorted(
        issue_types,
        key=lambda t: (
            STATUS_ORDER[status_of(t)],
            PRIMARY_PRIORITY.index(t) if t in PRIMARY_PRIORITY else len(PRIMARY_PRIORITY),
        ),
    )[0]


def _pair_issues(
    group: Group, cfg: MatchConfig
) -> tuple[list[Issue], dict[str, Any], Decimal, Decimal]:
    books, portal = group.books, group.portal
    b_facts, p_facts = _side_facts(books), _side_facts(portal)
    b_taxable = Decimal(b_facts["taxable_value"])
    p_taxable = Decimal(p_facts["taxable_value"])
    taxable_diff = b_taxable - p_taxable
    tax_diff = Decimal(b_facts["total_tax"]) - Decimal(p_facts["total_tax"])
    head_diffs = {
        h: Decimal(b_facts[h]) - Decimal(p_facts[h]) for h in ("igst", "cgst", "sgst", "cess")
    }
    base = b_taxable if b_taxable != 0 else p_taxable

    issues: list[Issue] = []
    if group.kind == "SPLIT":
        issues.append(Issue("SPLIT_BOOKING", "AMBER", {"books_entries": len(books)}))
    if group.via == "NORMALISED" and any(
        b.raw.strip().upper() != p.raw.strip().upper() for b in books for p in portal
    ):
        issues.append(
            Issue("INVOICE_NO_FORMAT", "AMBER", {"books": books[0].raw, "portal": portal[0].raw})
        )
    if group.via == "CROSS_GSTIN":
        issues.append(
            Issue("GSTIN_MISMATCH", "RED", {"books": books[0].gstin, "portal": portal[0].gstin})
        )
    amount = _amount_issue(taxable_diff, tax_diff, base, cfg)
    if amount:
        issues.append(Issue(amount, status_of(amount), {}))
    heads_known = all(r.heads_known for r in (*books, *portal))
    if (
        heads_known
        and abs(tax_diff) <= cfg.tolerance
        and any(abs(d) > cfg.tolerance for d in head_diffs.values())
    ):
        issues.append(
            Issue("TAX_HEAD_MISMATCH", "RED", {h: _money(d) for h, d in head_diffs.items()})
        )
    if any(p.reverse_charge for p in portal):
        issues.append(Issue("RCM", "AMBER", {}))
    if any(not p.itc_available for p in portal):
        reason = next((p.itc_reason for p in portal if not p.itc_available), None)
        issues.append(Issue("ITC_NOT_AVAILABLE", "RED", {"portal_reason": reason}))
    if {b.date for b in books} != {p.date for p in portal}:
        issues.append(
            Issue(
                "DATE_DIFF",
                "INFO",
                {"books": books[0].date.isoformat(), "portal": portal[0].date.isoformat()},
            )
        )
    if not heads_known:
        issues.append(Issue("HEADS_UNKNOWN", "INFO", {}))

    pct = (abs(taxable_diff) / abs(base) * HUNDRED).quantize(CENT) if base else None
    facts = {
        "books": b_facts,
        "portal": p_facts,
        "differences": {
            "taxable_value": _money(taxable_diff),
            "total_tax": _money(tax_diff),
            **{h: _money(d) for h, d in head_diffs.items()},
            "taxable_value_pct": str(pct) if pct is not None else None,
        },
        "portal_lower": tax_diff > 0,
    }
    return issues, facts, taxable_diff, tax_diff


def _leftover_type(group: Group) -> str:
    if group.hint is not None:
        return "POSSIBLE_TYPO"
    if group.books:
        return (
            "CN_MISSING_ON_PORTAL" if group.books[0].doc == "CREDIT_NOTE" else "MISSING_ON_PORTAL"
        )
    return "CN_MISSING_IN_BOOKS" if group.portal[0].doc == "CREDIT_NOTE" else "MISSING_IN_BOOKS"


def classify(group: Group, cfg: MatchConfig) -> Classification:
    issues: list[Issue] = []
    facts: dict[str, Any] = {}
    taxable_diff = tax_diff = None
    portal_lower = None

    if group.kind == "NA":
        record = group.records[0]
        issues.append(Issue("NOT_APPLICABLE", "GREY", {"reason": record.na_reason}))
        facts = {"side": record.side.lower(), record.side.lower(): _side_facts([record])}
    elif group.kind == "DUPLICATE":
        record = group.records[0]
        dup = "DUPLICATE_IN_BOOKS" if record.side == "BOOKS" else "DUPLICATE_ON_PORTAL"
        issues.append(Issue(dup, "RED", {}))
        facts = {record.side.lower(): _side_facts([record])}
    elif group.kind == "AMBIGUOUS":
        issues.append(
            Issue(
                "AMBIGUOUS",
                "AMBER",
                {
                    "books": len(group.books),
                    "candidates": len(group.portal) + len(group.candidates),
                },
            )
        )
        facts = {"books": _side_facts(group.books)}
    elif group.kind == "LEFTOVER":
        leftover = _leftover_type(group)
        details = {"hint_type": group.hint.hint_type} if group.hint else {}
        issues.append(Issue(leftover, status_of(leftover), details))
        record = group.records[0]
        facts = {record.side.lower(): _side_facts([record])}
    else:  # PAIR, SPLIT
        issues, facts, taxable_diff, tax_diff = _pair_issues(group, cfg)
        portal_lower = tax_diff > 0

    if any(r.is_amendment for r in (*group.portal, *group.candidates)):
        issues.append(
            Issue(
                "AMENDED", "INFO", {"original": group.portal[0].amends_no if group.portal else None}
            )
        )

    issue_types = [i.type for i in issues if i.severity != "INFO" and i.type in _ALL_TYPES]
    primary = _primary(issue_types) if group.kind in ("PAIR", "SPLIT") else issue_types[0]
    portal_section = next((r.section for r in group.portal), None)
    return Classification(
        type=primary,
        status=status_of(primary),
        rule_action=suggested_action(primary),
        allowed_actions=allowed_actions(primary, portal_section),
        issues=issues,
        facts=facts,
        taxable_diff=taxable_diff,
        tax_diff=tax_diff,
        portal_lower=portal_lower,
    )


def input_hash(group: Group, classification: Classification) -> str:
    """Stable fingerprint of a row's facts; changes when re-imported data changes (DEC-10)."""
    payload = {
        "rules": RULE_TABLE_VERSION,
        "type": classification.type,
        "issues": sorted(i.type for i in classification.issues),
        "records": sorted(
            [
                r.side,
                r.gstin,
                r.raw,
                r.date.isoformat(),
                r.doc,
                _money(r.taxable),
                _money(r.igst),
                _money(r.cgst),
                _money(r.sgst),
                _money(r.cess),
            ]
            for r in group.records
        ),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
