"""Classification and guardrail tables (arch 6.4, 6.5). Single source of truth.

The same table drives: the row status, the rule-based suggested action, the buttons a
user may press (Phase 3), and the AI's instructions and output check (Phase 4).
Rows marked "(confirm with CA)" in the architecture are drafts until decisions D5-D7.
"""

from dataclasses import dataclass

RULE_TABLE_VERSION = "draft-1"

ACCEPT, REJECT, PENDING, DEFER, NONE = "ACCEPT", "REJECT", "PENDING", "DEFER", "NONE"
IMS_ACTIONS = (ACCEPT, PENDING, REJECT)


@dataclass(frozen=True)
class Rule:
    status: str  # GREEN | AMBER | RED | GREY
    suggested: str
    allowed: tuple[str, ...]
    reminder: bool = False
    needs_confirmation: bool = False
    bulk_accept: bool = False


RULES: dict[str, Rule] = {
    "MATCHED": Rule("GREEN", ACCEPT, IMS_ACTIONS, bulk_accept=True),
    "INVOICE_NO_FORMAT": Rule("AMBER", ACCEPT, IMS_ACTIONS, needs_confirmation=True),
    "SPLIT_BOOKING": Rule("AMBER", ACCEPT, IMS_ACTIONS, needs_confirmation=True),
    "AMOUNT_DIFF_SMALL": Rule("AMBER", PENDING, IMS_ACTIONS, reminder=True),
    "AMBIGUOUS": Rule("AMBER", PENDING, (PENDING,)),
    "POSSIBLE_TYPO": Rule("AMBER", PENDING, (PENDING,)),
    "RCM": Rule("AMBER", PENDING, IMS_ACTIONS),
    "AMOUNT_DIFF_BIG": Rule("RED", PENDING, IMS_ACTIONS, reminder=True),
    "TAX_HEAD_MISMATCH": Rule("RED", PENDING, IMS_ACTIONS, reminder=True),
    "MISSING_ON_PORTAL": Rule("RED", DEFER, (DEFER,), reminder=True),
    "MISSING_IN_BOOKS": Rule("RED", PENDING, IMS_ACTIONS),
    "CN_MISSING_ON_PORTAL": Rule("RED", DEFER, (DEFER,), reminder=True),
    "CN_MISSING_IN_BOOKS": Rule("RED", PENDING, IMS_ACTIONS),
    "GSTIN_MISMATCH": Rule("RED", REJECT, IMS_ACTIONS, reminder=True),
    "ITC_NOT_AVAILABLE": Rule("RED", PENDING, (PENDING, REJECT)),
    "DUPLICATE_IN_BOOKS": Rule("RED", DEFER, (DEFER,)),
    "DUPLICATE_ON_PORTAL": Rule("RED", REJECT, (PENDING, REJECT), reminder=True),
    "NOT_APPLICABLE": Rule("GREY", NONE, ()),
}

# Issues that are shown on a row but never change its status (arch 6.4).
INFO_ISSUES = frozenset(
    {
        "DATE_DIFF",
        "AMENDED",
        "CARRIED_FORWARD",
        "BOOKED_EARLIER_PERIOD",
        "MANUAL_MATCH",
        "TAX_COMPUTED",
        "HEADS_UNKNOWN",
        "QUARTERLY_SUPPLIER",
        "DEADLINE_NEAR",
    }
)

STATUS_ORDER = {"RED": 0, "AMBER": 1, "GREEN": 2, "GREY": 3}

# When a pair has several issues, the primary type is the worst status first, then this order.
PRIMARY_PRIORITY = (
    "GSTIN_MISMATCH",
    "ITC_NOT_AVAILABLE",
    "TAX_HEAD_MISMATCH",
    "AMOUNT_DIFF_BIG",
    "AMOUNT_DIFF_SMALL",
    "RCM",
    "SPLIT_BOOKING",
    "INVOICE_NO_FORMAT",
)

# IMS actions allowed per portal record type (IMS-02). Draft: all allowed until the CA
# rules on decision D6 (docs/decisions/D6-ims-actions-and-banner.md).
IMS_RECORD_LIMITS: dict[str, tuple[str, ...]] = {
    "B2B": IMS_ACTIONS,
    "B2BA": IMS_ACTIONS,
    "CDNR": IMS_ACTIONS,
    "CDNRA": IMS_ACTIONS,
}


def status_of(mismatch_type: str) -> str:
    return RULES[mismatch_type].status


def suggested_action(mismatch_type: str) -> str:
    return RULES[mismatch_type].suggested


def allowed_actions(mismatch_type: str, portal_section: str | None = None) -> list[str]:
    """Guardrail-allowed actions, narrowed by IMS limits for the portal record type.

    DEFER is an app-only action ("do not claim this month") and is never narrowed.
    """
    allowed = RULES[mismatch_type].allowed
    if portal_section is None or portal_section not in IMS_RECORD_LIMITS:
        return list(allowed)
    limits = IMS_RECORD_LIMITS[portal_section]
    return [a for a in allowed if a == DEFER or a in limits]
