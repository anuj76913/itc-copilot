"""Clearing and rebuilding a run's results without losing users' decisions (DEC-10, IMS-04).

Before results are rebuilt (re-match, re-import, re-mapping), every current decision is
saved as a snapshot keyed by the row's identity (which invoices it links). When the new
results are stored, a row with the same identity gets the decision back; if its facts
changed (different input hash), it is marked "review again".
"""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    AiSuggestion,
    Decision,
    DecisionSnapshot,
    MatchHint,
    MatchIssue,
    MatchResult,
    MatchResultInvoice,
    ReconRun,
    SuggestionFeedback,
)

NO_DECISION = "CLEARED"


def snapshot_decisions(session: Session, run: ReconRun) -> int:
    rows = session.execute(
        select(MatchResult, Decision)
        .join(Decision, Decision.id == MatchResult.current_decision_id)
        .where(MatchResult.run_id == run.id, Decision.action != NO_DECISION)
    ).all()
    for result, decision in rows:
        session.add(
            DecisionSnapshot(
                run_id=run.id,
                identity_key=result.identity_key,
                input_hash=result.input_hash,
                action=decision.action,
                note=decision.note,
                followed_suggestion=decision.followed_suggestion,
                decided_by=decision.decided_by,
                decided_at=decision.decided_at,
                details={"type": result.primary_mismatch_type},
            )
        )
    return len(rows)


def delete_results(session: Session, result_ids: list[int]) -> None:
    """Delete specific result rows and everything hanging off them."""
    if not result_ids:
        return
    session.execute(
        delete(MatchHint).where(
            MatchHint.books_result_id.in_(result_ids) | MatchHint.portal_result_id.in_(result_ids)
        )
    )
    suggestion_ids = select(AiSuggestion.id).where(AiSuggestion.match_result_id.in_(result_ids))
    session.execute(
        delete(SuggestionFeedback).where(SuggestionFeedback.ai_suggestion_id.in_(suggestion_ids))
    )
    for table, column in (
        (Decision, Decision.match_result_id),
        (AiSuggestion, AiSuggestion.match_result_id),
        (MatchIssue, MatchIssue.match_result_id),
        (MatchResultInvoice, MatchResultInvoice.match_result_id),
    ):
        session.execute(delete(table).where(column.in_(result_ids)))
    session.execute(delete(MatchResult).where(MatchResult.id.in_(result_ids)))


def clear_match_results(session: Session, run: ReconRun) -> None:
    snapshot_decisions(session, run)
    ids = list(session.scalars(select(MatchResult.id).where(MatchResult.run_id == run.id)))
    session.execute(delete(MatchHint).where(MatchHint.run_id == run.id))
    delete_results(session, ids)


def reset_after_import_change(session: Session, run: ReconRun) -> None:
    """Imported data changed: results are rebuilt at the next match; decisions are kept
    as snapshots and come back on rows that are still the same."""
    if run.status in ("MATCHED", "MATCHING") or run.matched_at is not None:
        clear_match_results(session, run)
        run.status = "IMPORTED"
        run.matched_at = None
        run.match_stats = {}
        run.sanity_warning = None
        run.sanity_acknowledged = False
        run.match_progress = 0
