from app.rules.guardrail import (
    INFO_ISSUES,
    RULES,
    allowed_actions,
    status_of,
    suggested_action,
)
from scripts.generate_golden_samples import RULE_ACTION, STATUS


def test_golden_generator_mirrors_the_rule_table() -> None:
    """The golden expectations and the app must use the same table (arch 6.5)."""
    assert set(STATUS) == set(RULES)
    for mismatch_type, rule in RULES.items():
        assert STATUS[mismatch_type] == rule.status, mismatch_type
        assert RULE_ACTION[mismatch_type] == rule.suggested, mismatch_type


def test_suggested_action_is_always_allowed() -> None:
    for mismatch_type, rule in RULES.items():
        if rule.suggested != "NONE":
            assert rule.suggested in rule.allowed, mismatch_type


def test_books_only_rows_can_only_be_deferred() -> None:  # IMS-06, DEC-04
    for mismatch_type in ("MISSING_ON_PORTAL", "CN_MISSING_ON_PORTAL", "DUPLICATE_IN_BOOKS"):
        assert allowed_actions(mismatch_type) == ["DEFER"]


def test_accept_disabled_where_it_makes_no_sense() -> None:
    assert "ACCEPT" not in allowed_actions("ITC_NOT_AVAILABLE")
    assert allowed_actions("AMBIGUOUS") == ["PENDING"]
    assert allowed_actions("NOT_APPLICABLE") == []


def test_only_green_is_bulk_acceptable() -> None:  # DEC-02
    assert [t for t, r in RULES.items() if r.bulk_accept] == ["MATCHED"]


def test_ims_limits_never_remove_defer() -> None:
    assert allowed_actions("MISSING_ON_PORTAL", "B2B") == ["DEFER"]
    assert allowed_actions("MATCHED", "B2B") == ["ACCEPT", "PENDING", "REJECT"]


def test_helpers() -> None:
    assert status_of("GSTIN_MISMATCH") == "RED"
    assert suggested_action("GSTIN_MISMATCH") == "REJECT"
    assert not INFO_ISSUES & set(RULES)
