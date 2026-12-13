"""Reminder status shared by decisions, matching, rows and the summary (Phase 5).

Kept free of service imports so those modules can use it without import cycles.
"""

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Decision, MatchResult, ReconRun, SupplierMessage
from app.rules.guardrail import RULES
from app.services import audit

OPEN_STATUSES = ("DRAFTED", "COPIED")
REMINDER_TYPES = frozenset(t for t, r in RULES.items() if r.reminder)


def row_states(session: Session, run: ReconRun) -> dict[str, tuple[str, str | None, MatchResult]]:
    session.flush()  # sessions do not autoflush; include decisions made in this request
    rows = session.execute(
        select(MatchResult, Decision.action)
        .outerjoin(Decision, Decision.id == MatchResult.current_decision_id)
        .where(MatchResult.run_id == run.id)
    ).all()
    return {r.identity_key: (r.primary_mismatch_type, action, r) for r, action in rows}


def refresh_messages(session: Session, run: ReconRun) -> int:
    """Close reminders whose issues are all resolved, and reopen them if a resolution is
    undone (DEC-08, MSG-05). Returns how many changed status. An item is open while its
    row still exists, still needs the supplier, and has not been accepted by the user.
    NOT_NEEDED is set only here; RESOLVED (set by the user) is never changed."""
    messages = list(
        session.scalars(
            select(SupplierMessage).where(
                SupplierMessage.run_id == run.id,
                SupplierMessage.status.in_((*OPEN_STATUSES, "NOT_NEEDED")),
            )
        )
    )
    if not messages:
        return 0
    states = row_states(session, run)
    changed = 0
    for message in messages:
        items = []
        for item in message.items:
            state = states.get(item["identity_key"])
            is_open = bool(state and state[0] in REMINDER_TYPES and state[1] != "ACCEPT")
            items.append({**item, "open": is_open})
        if items != message.items:
            message.items = items
        if any(i["open"] for i in items):
            status = message.status
            if status == "NOT_NEEDED":
                status = "COPIED" if message.sent_at else "DRAFTED"
        else:
            status = "NOT_NEEDED"
        if status != message.status:
            audit.record(
                session, "MESSAGE_CLOSED" if status == "NOT_NEEDED" else "MESSAGE_UPDATED",
                org_id=message.org_id, actor=None, run_id=message.run_id,
                message_id=message.id, status=status, previous_status=message.status,
            )  # fmt: skip
            message.status = status
            changed += 1
    return changed


def open_reminder_keys(session: Session, run: ReconRun) -> dict[str, dict[str, Any]]:
    """identity_key -> open reminder info, for row badges and the summary."""
    session.flush()
    out: dict[str, dict[str, Any]] = {}
    for message in session.scalars(
        select(SupplierMessage)
        .where(SupplierMessage.run_id == run.id, SupplierMessage.status.in_(OPEN_STATUSES))
        .order_by(SupplierMessage.id)
    ):
        for item in message.items:
            if item.get("open"):
                out[item["identity_key"]] = {
                    "id": message.id,
                    "status": message.status,
                    "created_at": message.created_at,
                    "tax": item.get("tax", "0.00"),
                }
    return out


def awaiting_supplier(session: Session, run: ReconRun) -> tuple[int, Decimal]:
    keys = open_reminder_keys(session, run)
    return len(keys), sum((Decimal(v["tax"]) for v in keys.values()), Decimal(0))
