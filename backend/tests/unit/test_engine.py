"""Matching passes (arch 6.3) and classification (arch 6.4) on small, hand-built inputs."""

import itertools
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.common.gstin import build_gstin
from app.matching.classifier import classify
from app.matching.engine import Group, MatchConfig, match
from app.matching.normaliser import normalise_invoice_no
from app.matching.records import MatchRecord

S1 = build_gstin("27", "ZZZCA0001A")
S1_KA = build_gstin("29", "ZZZCA0001A")
S1_TN = build_gstin("33", "ZZZCA0001A")
S2 = build_gstin("27", "ZZZCA0002A")
CFG = MatchConfig()
_ids = itertools.count(1)


def rec(
    side: str,
    number: str = "INV-1",
    gstin: str | None = S1,
    when: date = date(2026, 11, 4),
    taxable: str = "1000",
    tax: str = "180",
    doc: str = "INVOICE",
    **extra: Any,
) -> MatchRecord:
    half = Decimal(tax) / 2
    heads = extra.pop("heads", {"cgst": half, "sgst": half})
    return MatchRecord(
        id=next(_ids),
        side=side,
        gstin=gstin,
        name="Supplier",
        raw=number,
        norm=normalise_invoice_no(number),
        date=when,
        doc=doc,
        taxable=Decimal(taxable),
        igst=Decimal(heads.get("igst", 0)),
        cgst=Decimal(heads.get("cgst", 0)),
        sgst=Decimal(heads.get("sgst", 0)),
        cess=Decimal(heads.get("cess", 0)),
        **extra,
    )


def b(**kw: Any) -> MatchRecord:
    return rec("BOOKS", **kw)


def p(**kw: Any) -> MatchRecord:
    return rec("PORTAL", **kw)


def run(books: list[MatchRecord], portal: list[MatchRecord]) -> list[tuple[Group, str, list[str]]]:
    outcome = match(books, portal, CFG)
    return [(g, (c := classify(g, CFG)).type, c.info) for g in outcome.groups]


def types(books: list[MatchRecord], portal: list[MatchRecord]) -> list[str]:
    return sorted(t for _, t, _ in run(books, portal))


def test_pass1_exact() -> None:
    groups = run([b()], [p()])
    assert [(g.kind, g.via, t) for g, t, _ in groups] == [("PAIR", "EXACT", "MATCHED")]


def test_pass2_normalised_flags_format() -> None:
    assert types([b(number="INV/001/26-27")], [p(number="1")]) == ["INVOICE_NO_FORMAT"]


def test_same_number_other_financial_year_does_not_pair() -> None:  # NRM-02
    books = [b(number="BP/7/25-26", when=date(2026, 3, 28)), b(number="BP/7/26-27")]
    portal = [p(number="BP-7", when=date(2026, 3, 28)), p(number="BP-7")]
    groups = run(books, portal)
    assert all(g.kind == "PAIR" for g, _, _ in groups)
    for g, _, _ in groups:
        assert g.books[0].date == g.portal[0].date


def test_same_number_from_different_suppliers() -> None:  # MAT-03
    assert types([b(), b(gstin=S2)], [p(), p(gstin=S2)]) == ["MATCHED", "MATCHED"]


def test_pass3_cross_gstin_same_pan() -> None:  # MAT-04
    assert types([b()], [p(gstin=S1_KA)]) == ["GSTIN_MISMATCH"]


def test_pass3_needs_matching_amounts() -> None:
    assert sorted(types([b()], [p(gstin=S1_KA, taxable="5000", tax="900")])) == [
        "MISSING_IN_BOOKS",
        "MISSING_ON_PORTAL",
    ]


def test_pass3_two_candidates_is_ambiguous() -> None:  # MAT-01
    groups = run([b()], [p(gstin=S1_KA), p(gstin=S1_TN)])
    ((group, kind, _),) = groups
    assert kind == "AMBIGUOUS"
    assert len(group.candidates) == 2 and group.portal == []


def test_portal_two_records_one_books_ambiguous() -> None:
    groups = run([b()], [p(taxable="1000"), p(taxable="2000", tax="360")])
    assert [t for _, t, _ in groups] == ["AMBIGUOUS"]


def test_split_booking_sums_match() -> None:  # MAT-02
    books = [b(taxable="600", tax="108"), b(taxable="400", tax="72")]
    assert types(books, [p()]) == ["SPLIT_BOOKING"]


def test_split_booking_sums_differ_is_ambiguous() -> None:
    books = [b(taxable="600", tax="108"), b(taxable="300", tax="54")]
    assert types(books, [p()]) == ["AMBIGUOUS"]


def test_duplicates_need_same_date_and_amounts() -> None:  # VAL-15, VAL-16
    assert types([b(), b()], [p()]) == ["DUPLICATE_IN_BOOKS", "MATCHED"]
    assert types([b()], [p(), p()]) == ["DUPLICATE_ON_PORTAL", "MATCHED"]
    # Different date: not a duplicate.
    assert "DUPLICATE_IN_BOOKS" not in types([b(), b(when=date(2026, 11, 5))], [p()])


def test_leftovers_and_credit_notes() -> None:  # DOC-02, DOC-03
    assert types([b(number="X1")], []) == ["MISSING_ON_PORTAL"]
    assert types([], [p(number="X1")]) == ["MISSING_IN_BOOKS"]
    assert types([b(number="CN-1", doc="CREDIT_NOTE")], []) == ["CN_MISSING_ON_PORTAL"]
    assert types([], [p(number="CN-1", doc="CREDIT_NOTE")]) == ["CN_MISSING_IN_BOOKS"]


def test_not_applicable_never_matches() -> None:  # DOC-11, AMT-10
    books = [b(gstin=None, na_reason="UNREGISTERED_SUPPLIER")]
    portal = [p(na_reason="ZERO_TAX")]
    assert types(books, portal) == ["NOT_APPLICABLE", "NOT_APPLICABLE"]


def test_amendment_replaces_original_in_same_run() -> None:  # DOC-05
    original = p(taxable="900", tax="162")
    amended = p(amends_no="INV-1", amends_date=date(2026, 11, 4), section="B2BA")
    groups = run([b()], [original, amended])
    ((group, kind, info),) = groups
    assert kind == "MATCHED"
    assert group.portal == [amended]
    assert group.superseded == [original]
    assert info == ["AMENDED"]


@pytest.mark.parametrize(
    ("books", "portal", "hint"),
    [
        (b(gstin=build_gstin("27", "ZZZCA0010A")), p(), "GSTIN_TYPO"),  # MAT-05
        (b(number="4512"), p(number="4521"), "NUMBER_TYPO"),  # MAT-06
        (b(number="1O1", taxable="5"), p(number="101"), "NUMBER_TYPO"),  # NRM-09 look-alike
        (
            b(number="CN-9", taxable="-1000"),
            p(number="CN-9", doc="CREDIT_NOTE"),
            "DOC_TYPE",
        ),  # MAT-12
    ],
)
def test_hints_link_leftovers_without_pairing(
    books: MatchRecord, portal: MatchRecord, hint: str
) -> None:
    outcome = match([books], [portal], CFG)
    assert [h.hint_type for h in outcome.hints] == [hint]
    assert {g.kind for g in outcome.groups} == {"LEFTOVER"}
    assert {classify(g, CFG).type for g in outcome.groups} == {"POSSIBLE_TYPO"}


def test_number_without_usable_characters_never_matches() -> None:  # NRM-05
    assert types([b(number="---")], [p(number="---")]) == ["MISSING_IN_BOOKS", "MISSING_ON_PORTAL"]


def test_hint_needs_a_unique_candidate() -> None:
    outcome = match([b(number="4512")], [p(number="4521"), p(number="4522")], CFG)
    assert outcome.hints == []


# --- Classifier ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("books_taxable", "portal_taxable", "expected"),
    [
        ("50000", "49990", "MATCHED"),  # AMT-01: Rs 10.00
        ("50000", "49989.99", "AMOUNT_DIFF_SMALL"),  # AMT-02: Rs 10.01
        ("100000", "99000", "AMOUNT_DIFF_SMALL"),  # Rs 1,000 and exactly 1%
        ("100000", "98999.99", "AMOUNT_DIFF_BIG"),  # Rs 1,000.01
        ("500", "489", "AMOUNT_DIFF_BIG"),  # AMT-06: 2.2%
        ("20000000", "19998500", "AMOUNT_DIFF_BIG"),  # AMT-07: Rs 1,500
    ],
)
def test_amount_thresholds(books_taxable: str, portal_taxable: str, expected: str) -> None:
    assert types([b(taxable=books_taxable)], [p(taxable=portal_taxable)]) == [expected]


def test_tax_difference_counts_too() -> None:  # AMT-03
    assert types([b(tax="120")], [p(tax="180")]) == ["AMOUNT_DIFF_BIG"]


def test_tax_head_mismatch() -> None:  # AMT-04
    portal = p(heads={"igst": Decimal(180)})
    assert types([b()], [portal]) == ["TAX_HEAD_MISMATCH"]


def test_tax_heads_unknown_skips_head_check() -> None:  # IMP-21
    portal = p(heads={"igst": Decimal(180)})
    groups = run([b(heads_known=False)], [portal])
    assert [(t, info) for _, t, info in groups] == [("MATCHED", ["HEADS_UNKNOWN"])]


def test_portal_flags() -> None:  # DOC-07, DOC-08
    assert types([b()], [p(reverse_charge=True)]) == ["RCM"]
    assert types([b()], [p(itc_available=False, itc_reason="POS")]) == ["ITC_NOT_AVAILABLE"]


def test_date_difference_is_info_only() -> None:  # MAT-07
    groups = run([b()], [p(when=date(2026, 11, 5))])
    assert [(t, info) for _, t, info in groups] == [("MATCHED", ["DATE_DIFF"])]


def test_worst_issue_wins_and_all_are_kept() -> None:
    outcome = match([b(number="INV/1/26-27", taxable="1000")], [p(number="1", taxable="5000")], CFG)
    c = classify(outcome.groups[0], CFG)
    assert c.type == "AMOUNT_DIFF_BIG"
    assert c.status == "RED"
    assert set(c.issue_types) == {"AMOUNT_DIFF_BIG", "INVOICE_NO_FORMAT"}


def test_facts_for_the_ai() -> None:  # AMT-03, AMT-08
    outcome = match([b(taxable="108000", tax="19440")], [p(taxable="100000", tax="18000")], CFG)
    c = classify(outcome.groups[0], CFG)
    assert c.facts["differences"]["taxable_value"] == "8000.00"
    assert c.facts["differences"]["taxable_value_pct"] == "7.41"
    assert c.facts["books"]["implied_rate_pct"] == "18.00"
    assert c.portal_lower is True
    assert c.allowed_actions == ["ACCEPT", "PENDING", "REJECT"]
