"""Decisions and the ITC summary (arch 6.7, 6.8; edge cases DEC-01 to DEC-12, SUM-01 to SUM-07).

The system only suggests; every decision is a user action (principle P2). Decisions are
append-only: a row points at its current decision, and earlier ones stay in history.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.models import (
    AiSuggestion,
    Decision,
    Invoice,
    MatchResult,
    MatchResultInvoice,
    Organisation,
    ReconRun,
    User,
)
from app.rules.guardrail import RULE_TABLE_VERSION
from app.services import audit
from app.services.periods import deadline_info
from app.services.periods import today as periods_today
from app.services.reminder_status import awaiting_supplier, refresh_messages
from app.settings import get_settings

CLEARED = "CLEARED"
ACTIONS = ("ACCEPT", "REJECT", "PENDING", "DEFER")
ZERO = Decimal("0.00")

ACTION_NOT_ALLOWED_REASONS = {
    "MISSING_ON_PORTAL": "This invoice is not on the portal, so it cannot be accepted or rejected.",
    "CN_MISSING_ON_PORTAL": "This credit note is not on the portal yet.",
    "DUPLICATE_IN_BOOKS": "This is an extra copy in your books; it can only be left unclaimed.",
    "ITC_NOT_AVAILABLE": "The portal says ITC is not available on this invoice.",
    "AMBIGUOUS": "Pick the correct match first.",
    "POSSIBLE_TYPO": "Confirm or dismiss the possible match first.",
    "NOT_APPLICABLE": "This row is not part of ITC.",
}


@dataclass
class DecisionRequest:
    row_ids: list[int]
    action: str
    row_versions: dict[int, int]
    note: str | None = None
    pattern_confirmed: bool = False


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


class DecisionService:
    def __init__(self, session: Session, org: Organisation, user: User) -> None:
        self.session = session
        self.org = org
        self.user = user

    # --- Checks ----------------------------------------------------------------------

    def _check_run(self, run: ReconRun) -> None:
        if run.status == "LOCKED":
            raise ApiError(409, "RUN_LOCKED", "This month is locked; decisions cannot change.")
        if run.status != "MATCHED":
            raise ApiError(409, "NOT_MATCHED", "Run matching before taking decisions.")

    def _rows(self, run: ReconRun, row_ids: list[int]) -> list[MatchResult]:
        if not row_ids:
            raise ApiError(422, "NO_ROWS", "Choose at least one row.")
        rows = list(
            self.session.scalars(
                select(MatchResult).where(MatchResult.run_id == run.id, MatchResult.id.in_(row_ids))
            )
        )
        found = {r.id for r in rows}
        missing = [i for i in row_ids if i not in found]
        if missing:
            raise ApiError(404, "not_found", "Some rows were not found.", {"rows": missing})
        order = {row_id: index for index, row_id in enumerate(row_ids)}
        return sorted(rows, key=lambda r: order[r.id])

    def current_decision(self, row: MatchResult) -> Decision | None:
        if row.current_decision_id is None:
            return None
        decision = self.session.get(Decision, row.current_decision_id)
        return decision if decision and decision.action != CLEARED else None

    # --- Deciding --------------------------------------------------------------------

    def decide(
        self, run: ReconRun, request: DecisionRequest
    ) -> tuple[list[MatchResult], str | None]:
        self._check_run(run)
        if request.action not in ACTIONS:
            raise ApiError(422, "ACTION_INVALID", f"Action must be one of {', '.join(ACTIONS)}.")
        rows = self._rows(run, list(dict.fromkeys(request.row_ids)))
        note = (request.note or "").strip() or None

        kind = "SINGLE"
        if len(rows) > 1:
            if request.pattern_confirmed:
                self._check_pattern(rows, request.action)
                kind = "PATTERN"
            else:
                self._check_bulk(rows, request.action)
                kind = "BULK"

        conflicts = [
            {"row_id": r.id, "row_version": r.row_version, "decided_by": self._decider(r)}
            for r in rows
            if request.row_versions.get(r.id) != r.row_version
        ]
        if conflicts:
            raise ApiError(
                409,
                "ROW_CHANGED",
                "Someone else changed this row. Reload to see the latest decision.",
                {"rows": conflicts},
            )
        for row in rows:
            if request.action not in (row.allowed_actions or []):
                raise ApiError(
                    422,
                    "ACTION_NOT_ALLOWED",
                    ACTION_NOT_ALLOWED_REASONS.get(
                        row.primary_mismatch_type, "This action is not allowed for this row."
                    ),
                    {"row_id": row.id, "allowed": row.allowed_actions},
                )
            if request.action != row.rule_action and note is None:
                raise ApiError(
                    422,
                    "NOTE_REQUIRED",
                    "Add a note explaining why you are not following the suggestion.",
                    {"row_id": row.id, "suggested": row.rule_action},
                )
        batch = uuid.uuid4().hex if kind != "SINGLE" else None
        for row in rows:
            self._record(run, row, request.action, note, kind, batch)
        refresh_messages(self.session, run)
        self.session.commit()
        return rows, batch

    def accept_all_green(self, run: ReconRun, expected_count: int | None) -> tuple[int, str | None]:
        """One click for every undecided Green row (DEC-01, DEC-02)."""
        self._check_run(run)
        rows = [
            r
            for r in self.session.scalars(
                select(MatchResult).where(
                    MatchResult.run_id == run.id, MatchResult.primary_mismatch_type == "MATCHED"
                )
            )
            if self.current_decision(r) is None or r.needs_review
        ]
        if not rows:
            raise ApiError(409, "NOTHING_TO_ACCEPT", "There are no matched rows left to accept.")
        if expected_count is not None and expected_count != len(rows):
            raise ApiError(
                409,
                "GREEN_CHANGED",
                "The number of matched rows has changed. Check the count and try again.",
                {"count": len(rows)},
            )
        batch = uuid.uuid4().hex
        for row in rows:
            self._record(run, row, "ACCEPT", None, "BULK", batch)
        refresh_messages(self.session, run)
        self.session.commit()
        return len(rows), batch

    def undo_last_bulk(self, run: ReconRun) -> tuple[int, str]:
        """Undo the last bulk or pattern action (DEC-06). New decisions restore what was
        there before; nothing is deleted."""
        self._check_run(run)
        undone = {
            b
            for b in self.session.scalars(
                select(Decision.undo_of_batch).where(
                    Decision.run_id == run.id, Decision.undo_of_batch.is_not(None)
                )
            )
        }
        last = self.session.scalars(
            select(Decision)
            .where(
                Decision.run_id == run.id,
                Decision.kind.in_(("BULK", "PATTERN")),
                Decision.batch_id.is_not(None),
            )
            .order_by(Decision.id.desc())
        )
        batch_id = next((d.batch_id for d in last if d.batch_id not in undone), None)
        if batch_id is None:
            raise ApiError(409, "NOTHING_TO_UNDO", "There is no bulk action to undo.")
        count = 0
        for decision in self.session.scalars(
            select(Decision).where(Decision.batch_id == batch_id).order_by(Decision.id)
        ):
            row = self.session.get(MatchResult, decision.match_result_id)
            if row is None or row.current_decision_id != decision.id:
                continue  # changed again since; leave the newer decision alone
            previous = (
                self.session.get(Decision, decision.previous_decision_id)
                if decision.previous_decision_id
                else None
            )
            restored = Decision(
                run_id=run.id,
                match_result_id=row.id,
                action=previous.action if previous else CLEARED,
                note=previous.note if previous else None,
                followed_suggestion=previous.followed_suggestion if previous else False,
                kind="UNDO",
                undo_of_batch=batch_id,
                after_unlock=run.unlocked_at is not None,
                previous_decision_id=decision.id,
                row_version=row.row_version + 1,
                decided_by=self.user.id,
            )
            self.session.add(restored)
            self.session.flush()
            row.current_decision_id = restored.id
            row.row_version += 1
            count += 1
        audit.record(self.session, "UNDO", org_id=self.org.id, actor=self.user, run=run,
                     batch_id=batch_id, count=count)  # fmt: skip
        refresh_messages(self.session, run)
        self.session.commit()
        return count, batch_id

    def _check_bulk(self, rows: list[MatchResult], action: str) -> None:
        not_green = [r.id for r in rows if r.primary_mismatch_type != "MATCHED"]
        if action != "ACCEPT" or not_green:
            raise ApiError(
                422,
                "BULK_NOT_ALLOWED",
                "Only matched (green) rows can be accepted together. Decide the others one by one.",
                {"rows": not_green},
            )

    def _check_pattern(self, rows: list[MatchResult], action: str) -> None:
        """DEC-11: accept all format-only rows of one supplier after one confirmation."""
        suppliers = {r.supplier_gstin for r in rows}
        wrong = [r.id for r in rows if r.primary_mismatch_type != "INVOICE_NO_FORMAT"]
        if action != "ACCEPT" or wrong or len(suppliers) != 1:
            raise ApiError(
                422,
                "PATTERN_INVALID",
                "A supplier pattern covers only format-only rows of one supplier.",
                {"rows": wrong},
            )

    def _decider(self, row: MatchResult) -> str | None:
        decision = self.current_decision(row)
        if decision is None:
            return None
        user = self.session.get(User, decision.decided_by)
        return user.name if user else None

    def _record(
        self,
        run: ReconRun,
        row: MatchResult,
        action: str,
        note: str | None,
        kind: str,
        batch: str | None,
    ) -> None:
        decision = Decision(
            run_id=run.id,
            match_result_id=row.id,
            action=action,
            note=note[:1000] if note else None,
            followed_suggestion=action == row.rule_action,
            kind=kind,
            batch_id=batch,
            previous_decision_id=row.current_decision_id,
            row_version=row.row_version + 1,
            after_unlock=run.unlocked_at is not None,
            decided_by=self.user.id,
        )
        previous = (
            self.session.get(Decision, row.current_decision_id) if row.current_decision_id else None
        )
        self.session.add(decision)
        self.session.flush()
        row.current_decision_id = decision.id
        row.row_version += 1
        row.needs_review = False
        # Audit: who decided what, when, and on which suggestion (arch 6.10).
        suggestion = self.session.scalars(
            select(AiSuggestion)
            .where(AiSuggestion.match_result_id == row.id)
            .order_by(AiSuggestion.id.desc())
        ).first()
        audit.record(
            self.session, "DECISION", org_id=self.org.id, actor=self.user, run=run,
            identity_key=row.identity_key, row_id=row.id, decision_id=decision.id,
            action=action, previous_action=previous.action if previous else None,
            kind=kind, batch_id=batch, note=note, after_unlock=decision.after_unlock or None,
            followed_suggestion=decision.followed_suggestion, rule_action=row.rule_action,
            mismatch_type=row.primary_mismatch_type, input_hash=row.input_hash,
            rule_table_version=run.rule_table_version or RULE_TABLE_VERSION,
            suggestion_id=suggestion.id if suggestion else None,
            suggestion_source=suggestion.source if suggestion else None,
            suggested_action=suggestion.suggested_action if suggestion else None,
            model=suggestion.model if suggestion else None,
            prompt_version=suggestion.prompt_version if suggestion else None,
        )  # fmt: skip

    # --- Summary (arch 6.8) ----------------------------------------------------------

    def summary(self, run: ReconRun) -> dict[str, Any]:
        """Draft definitions pending decision D2:

        - Total ITC: tax of every in-scope row, portal value where there is one, otherwise
          books; Grey rows and extra duplicate copies are left out (SUM-05).
        - Safe to claim: Accepted rows that are on the portal with ITC available; the lower
          of books and portal when both exist (SUM-01). Credit notes are negative (SUM-02).
        - At risk: Amber/Red rows that are undecided, marked "review again", or decided
          Pending / Defer / Reject. Each row counts once (SUM-03).
        """
        rows = self.session.execute(
            select(
                MatchResult.id,
                MatchResult.status,
                MatchResult.primary_mismatch_type,
                MatchResult.books_tax,
                MatchResult.portal_tax,
                MatchResult.portal_itc_available,
                MatchResult.needs_review,
                Decision.action,
            )
            .outerjoin(Decision, Decision.id == MatchResult.current_decision_id)
            .where(MatchResult.run_id == run.id)
        ).all()
        total = safe = at_risk = green_tax = ZERO
        needs_action = review_again = decided = green_left = not_applicable = 0
        books_dates: dict[int, list[date]] = defaultdict(list)
        for row_id, invoice_date in self.session.execute(
            select(MatchResultInvoice.match_result_id, Invoice.invoice_date)
            .join(Invoice, Invoice.id == MatchResultInvoice.invoice_id)
            .join(MatchResult, MatchResult.id == MatchResultInvoice.match_result_id)
            .where(
                MatchResult.run_id == run.id,
                MatchResultInvoice.side == "BOOKS",
                MatchResultInvoice.role == "MATCH",
            )
        ).all():
            books_dates[row_id].append(invoice_date)
        settings, today = get_settings(), periods_today()
        deadline_rows, deadline_tax = 0, ZERO
        for row_id, status, mtype, books_tax, portal_tax, itc_ok, needs_review, raw_action in rows:
            action: str | None = None if raw_action == CLEARED else raw_action
            if deadline_info(books_dates.get(row_id, []), action, status, settings, today):
                deadline_rows += 1
                deadline_tax += books_tax or ZERO
            value = portal_tax if portal_tax is not None else (books_tax or ZERO)
            in_money = status != "GREY" and not mtype.startswith("DUPLICATE")
            if status == "GREY":
                not_applicable += 1
            if in_money:
                total += value
            if action:
                decided += 1
            if needs_review:
                review_again += 1
            if action == "ACCEPT" and portal_tax is not None and itc_ok is not False and in_money:
                safe += portal_tax if books_tax is None else min(books_tax, portal_tax)
            if status in ("AMBER", "RED"):
                open_row = action is None or needs_review
                if open_row:
                    needs_action += 1
                if in_money and (open_row or action in ("PENDING", "DEFER", "REJECT")):
                    at_risk += value
            if mtype == "MATCHED" and (action is None or needs_review):
                green_left += 1
                green_tax += value
        awaiting_count, awaiting_tax = awaiting_supplier(self.session, run)
        return {
            "run_id": run.id,
            "matched": run.status in ("MATCHED", "LOCKED"),
            "total_itc": _money(total),
            "safe_to_claim": _money(safe),
            "at_risk": _money(at_risk),
            "needs_action": needs_action,
            "review_again": review_again,
            "awaiting_supplier": awaiting_count,
            "awaiting_supplier_tax": _money(awaiting_tax),
            "not_applicable": not_applicable,
            "deadline_near": deadline_rows,
            "deadline_near_tax": _money(deadline_tax),
            "rows": len(rows),
            "decided": decided,
            "green_to_accept": green_left,
            "green_to_accept_tax": _money(green_tax),
            "definitions_version": "draft-D2",
        }
