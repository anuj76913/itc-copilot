"""Success and operational metrics (arch 12; Phase 7), and the weekly AI quality review.

All figures are per organisation and use only the app's own records (runs, decisions,
suggestions, reminders, open items, the audit log). Nothing leaves the server.

Definitions (draft; arch 12):
- Time to reconcile: run created -> locked (elapsed), and active review time = decision
  timestamps of the run grouped into sessions with gaps of at most 15 minutes.
- Suggestions accepted without edit: current decisions on Amber/Red rows that follow the
  suggestion, over all decided Amber/Red rows (target > 80% for AI suggestions).
- ITC recovered after reminders: tax of reminder items that were later resolved by the row
  matching or being accepted (same month), plus carried-forward items from reminded months
  matched in a later month.
"""

import statistics
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AiSuggestion,
    AuditEvent,
    Decision,
    Invoice,
    MatchResult,
    OpenItem,
    ReconRun,
    SourceFile,
    SuggestionFeedback,
    SupplierMessage,
    User,
)
from app.services.ai_suggestions import AI_STATUSES

SESSION_GAP = timedelta(minutes=15)
ZERO = Decimal(0)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def active_minutes(times: list[datetime]) -> float:
    """Review time from decision timestamps: gaps over 15 minutes start a new session;
    each session counts its span plus one minute for its first decision."""
    if not times:
        return 0.0
    ordered = sorted(_aware(t) for t in times)
    total = timedelta(minutes=1)
    for earlier, later in zip(ordered, ordered[1:], strict=False):
        gap = later - earlier
        total += gap if gap <= SESSION_GAP else timedelta(minutes=1)
    return round(total.total_seconds() / 60, 1)


class MetricsService:
    def __init__(self, session: Session, org_id: int) -> None:
        self.session = session
        self.org_id = org_id

    def _runs(self, since: datetime | None) -> list[ReconRun]:
        query = select(ReconRun).where(ReconRun.org_id == self.org_id)
        if since is not None:
            query = query.where(ReconRun.created_at >= since)
        return list(self.session.scalars(query.order_by(ReconRun.created_at)))

    # --- Success metrics ---------------------------------------------------------------

    def time_to_reconcile(self, runs: list[ReconRun]) -> dict[str, Any]:
        locked = [r for r in runs if r.locked_at is not None]
        decision_times: dict[int, list[datetime]] = defaultdict(list)
        if runs:
            for run_id, decided_at in self.session.execute(
                select(Decision.run_id, Decision.decided_at).where(
                    Decision.run_id.in_([r.id for r in runs]),
                    Decision.kind.in_(("SINGLE", "BULK", "PATTERN", "REUSED", "UNDO")),
                )
            ).all():
                decision_times[run_id].append(decided_at)
        per_run: list[dict[str, Any]] = [
            {
                "run_id": r.id,
                "period": r.return_period,
                "version": r.version,
                "elapsed_hours": round(
                    (_aware(r.locked_at) - _aware(r.created_at)).total_seconds() / 3600, 1
                )
                if r.locked_at
                else None,
                "active_review_minutes": active_minutes(decision_times.get(r.id, [])),
                "locked": r.locked_at is not None,
            }
            for r in runs
        ]
        active: list[float] = [float(p["active_review_minutes"]) for p in per_run if p["locked"]]
        elapsed: list[float] = [
            float(p["elapsed_hours"]) for p in per_run if p["elapsed_hours"] is not None
        ]
        return {
            "locked_runs": len(locked),
            "median_active_review_minutes": _median(active),
            "runs_under_60_minutes": sum(1 for m in active if m <= 60),
            "median_elapsed_hours": _median(elapsed),
            "per_run": per_run,
        }

    def suggestions_followed(self, runs: list[ReconRun]) -> dict[str, Any]:
        if not runs:
            return {"decided": 0, "followed_rate": None, "ai": {}, "template": {}}
        rows = self.session.execute(
            select(Decision.followed_suggestion, MatchResult.id)
            .join(MatchResult, MatchResult.current_decision_id == Decision.id)
            .where(
                MatchResult.run_id.in_([r.id for r in runs]),
                MatchResult.status.in_(AI_STATUSES),
                Decision.action != "CLEARED",
            )
        ).all()
        sources = {
            s.match_result_id: s.source
            for s in self.session.scalars(
                select(AiSuggestion).where(
                    AiSuggestion.match_result_id.in_([row_id for _, row_id in rows])
                )
            )
        }
        by_source: dict[str, list[bool]] = defaultdict(list)
        for followed, row_id in rows:
            by_source[sources.get(row_id, "TEMPLATE")].append(bool(followed))
        everything = [f for values in by_source.values() for f in values]
        return {
            "decided": len(everything),
            "followed_rate": _rate(sum(everything), len(everything)),
            "ai": {
                "decided": len(by_source["AI"]),
                "followed_rate": _rate(sum(by_source["AI"]), len(by_source["AI"])),
                "target": 0.8,
            },
            "template": {
                "decided": len(by_source["TEMPLATE"]),
                "followed_rate": _rate(sum(by_source["TEMPLATE"]), len(by_source["TEMPLATE"])),
            },
        }

    def recovered_after_reminders(self, runs: list[ReconRun]) -> dict[str, Any]:
        run_ids = [r.id for r in runs]
        if not run_ids:
            return {"reminders": 0, "same_month_tax": "0.00", "later_month_tax": "0.00"}
        messages = list(
            self.session.scalars(select(SupplierMessage).where(SupplierMessage.run_id.in_(run_ids)))
        )
        states = {
            (row.run_id, row.identity_key): (row.primary_mismatch_type, action)
            for row, action in self.session.execute(
                select(MatchResult, Decision.action)
                .outerjoin(Decision, Decision.id == MatchResult.current_decision_id)
                .where(MatchResult.run_id.in_(run_ids))
            ).all()
        }
        same_month = ZERO
        reminded: dict[int, set[tuple[str | None, str]]] = defaultdict(set)
        resolved_items = 0
        for message in messages:
            for item in message.items:
                reminded[message.run_id].add((item.get("books_gstin"), item["invoice_no"]))
                if item.get("open"):
                    continue
                state = states.get((message.run_id, item["identity_key"]))
                if state and (state[0] == "MATCHED" or state[1] == "ACCEPT"):
                    same_month += Decimal(str(item.get("tax", "0")))
                    resolved_items += 1
        later = ZERO
        later_items = 0
        for open_item, invoice in self.session.execute(
            select(OpenItem, Invoice)
            .join(Invoice, Invoice.id == OpenItem.invoice_id)
            .where(OpenItem.org_id == self.org_id, OpenItem.status == "MATCHED")
        ).all():
            if (invoice.supplier_gstin, invoice.invoice_no_raw) in reminded.get(
                open_item.from_run_id, set()
            ):
                later += invoice.total_tax
                later_items += 1
        return {
            "reminders": len(messages),
            "reminders_sent": sum(1 for m in messages if m.sent_at is not None),
            "resolved_same_month_items": resolved_items,
            "same_month_tax": f"{same_month:.2f}",
            "matched_later_items": later_items,
            "later_month_tax": f"{later:.2f}",
            "total_tax": f"{same_month + later:.2f}",
        }

    # --- Operational metrics -----------------------------------------------------------

    def ai_operations(self, runs: list[ReconRun], secondary_model: str) -> dict[str, Any]:
        run_ids = [r.id for r in runs]
        if not run_ids:
            return {}
        suggestions = list(
            self.session.scalars(
                select(AiSuggestion)
                .join(MatchResult, MatchResult.id == AiSuggestion.match_result_id)
                .where(MatchResult.run_id.in_(run_ids), AiSuggestion.ai_input_hash.is_not(None))
            )
        )
        ai = [s for s in suggestions if s.source == "AI"]
        fallbacks = [s for s in suggestions if s.source == "TEMPLATE"]
        reasons: Counter[str] = Counter()
        for s in fallbacks:
            for part in (s.fallback_reason or "UNKNOWN").split(";"):
                reasons[part.split(":")[-1]] += 1
        live = [s for s in ai if (s.tokens_in or 0) > 0]
        tokens_in = sum(s.tokens_in or 0 for s in live)
        cached = sum(s.cached_tokens or 0 for s in live)
        latencies = [s.latency_ms for s in live if s.latency_ms]
        feedback = (
            self.session.scalar(
                select(func.count())
                .select_from(SuggestionFeedback)
                .where(SuggestionFeedback.ai_suggestion_id.in_([s.id for s in ai]))
            )
            if ai
            else 0
        )
        attempted = len(ai) + len(fallbacks)
        return {
            "attempted_rows": attempted,
            "ai_explained": len(ai),
            "template_fallback_rate": _rate(len(fallbacks), attempted),
            "fallback_reasons": dict(reasons.most_common()),
            "guardrail_override_rate": _rate(sum(s.guardrail_override for s in ai), len(ai)),
            "number_check_failures": reasons.get("NUMBER_CHECK", 0),
            "secondary_model_rate": _rate(sum(s.model == secondary_model for s in ai), len(ai)),
            "rate_limited_calls": reasons.get("RATE_LIMIT", 0),
            "daily_limit_pauses": sum(1 for r in runs if r.ai_status == "PAUSED"),
            "not_helpful_rate": _rate(feedback or 0, len(ai)),
            "cache_reuse_rate": _rate(len(ai) - len(live), len(ai)),
            "prompt_cache_hit_rate": _rate(cached, tokens_in),
            "tokens_in": tokens_in,
            "tokens_out": sum(s.tokens_out or 0 for s in live),
            "tokens_per_run": round(
                (tokens_in + sum(s.tokens_out or 0 for s in live)) / len(run_ids)
            ),
            "latency_ms_mean": round(statistics.mean(latencies)) if latencies else None,
        }

    def review_operations(self, runs: list[ReconRun]) -> dict[str, Any]:
        run_ids = [r.id for r in runs]
        matched = [r for r in runs if r.matched_at is not None]
        events: Counter[str] = Counter()
        if run_ids:
            for event_type, count in self.session.execute(
                select(AuditEvent.event_type, func.count())
                .where(AuditEvent.run_id.in_(run_ids))
                .group_by(AuditEvent.event_type)
            ).all():
                events[event_type] = count
        confirmed, dismissed = events["HINT_CONFIRMED"], events["HINT_DISMISSED"]
        items = list(
            self.session.scalars(
                select(OpenItem).where(
                    OpenItem.org_id == self.org_id, OpenItem.from_run_id.in_(run_ids or [0])
                )
            )
        )
        return {
            "runs": len(runs),
            "matched_runs": len(matched),
            "sanity_warning_rate": _rate(sum(1 for r in matched if r.sanity_warning), len(matched)),
            "hints_confirmed": confirmed,
            "hints_dismissed": dismissed,
            "hint_confirm_rate": _rate(confirmed, confirmed + dismissed),
            "manual_pairs": events["MANUAL_PAIR"] - confirmed,
            "unpairs": events["UNPAIR"],
            "carried_forward_items": len(items),
            "carry_forward_match_rate": _rate(
                sum(1 for i in items if i.status == "MATCHED"), len(items)
            ),
            "unlocks": events["RUN_UNLOCKED"],
        }

    def file_sizes(self, runs: list[ReconRun]) -> dict[str, Any]:
        """For reviewing the file limits after real files (D10)."""
        run_ids = [r.id for r in runs]
        if not run_ids:
            return {"files": 0}
        counts = dict(
            self.session.execute(
                select(Invoice.source_file_id, func.count())
                .where(Invoice.run_id.in_(run_ids))
                .group_by(Invoice.source_file_id)
            ).all()
        )
        files = list(self.session.scalars(select(SourceFile).where(SourceFile.run_id.in_(run_ids))))
        return {
            "files": len(files),
            "largest_mb": round(max((f.size_bytes for f in files), default=0) / 1_048_576, 2),
            "most_rows": max((counts.get(f.id, 0) for f in files), default=0),
            "formats": dict(Counter(f.file_format for f in files)),
        }

    def dashboard(self, since: datetime | None, secondary_model: str) -> dict[str, Any]:
        runs = self._runs(since)
        return {
            "since": since.date().isoformat() if since else None,
            "generated_at": datetime.now(UTC).isoformat(),
            "time_to_reconcile": self.time_to_reconcile(runs),
            "suggestions_followed": self.suggestions_followed(runs),
            "recovered_after_reminders": self.recovered_after_reminders(runs),
            "ai": self.ai_operations(runs, secondary_model),
            "review": self.review_operations(runs),
            "files": self.file_sizes(runs),
        }

    # --- Weekly AI quality review (Phase 7 pilot) --------------------------------------

    def ai_review(self, since: datetime) -> dict[str, Any]:
        """Not-helpful flags, guardrail overrides and fallbacks since a date, with enough
        context (row, type, model, prompt version) to review them; no invoice data."""
        base = (
            select(AiSuggestion, MatchResult.run_id, MatchResult.primary_mismatch_type)
            .join(MatchResult, MatchResult.id == AiSuggestion.match_result_id)
            .join(ReconRun, ReconRun.id == MatchResult.run_id)
            .where(ReconRun.org_id == self.org_id, AiSuggestion.created_at >= since)
        )
        flagged = self.session.execute(
            select(
                SuggestionFeedback,
                AiSuggestion,
                MatchResult.run_id,
                MatchResult.primary_mismatch_type,
                User.name,
            )
            .join(AiSuggestion, AiSuggestion.id == SuggestionFeedback.ai_suggestion_id)
            .join(MatchResult, MatchResult.id == AiSuggestion.match_result_id)
            .join(ReconRun, ReconRun.id == MatchResult.run_id)
            .join(User, User.id == SuggestionFeedback.user_id)
            .where(ReconRun.org_id == self.org_id, SuggestionFeedback.created_at >= since)
            .order_by(SuggestionFeedback.id.desc())
        ).all()
        overrides = self.session.execute(
            base.where(AiSuggestion.guardrail_override.is_(True)).order_by(AiSuggestion.id.desc())
        ).all()
        fallbacks = self.session.execute(
            base.where(AiSuggestion.source == "TEMPLATE", AiSuggestion.fallback_reason.is_not(None))
        ).all()
        by_type: Counter[str] = Counter()
        by_reason: Counter[str] = Counter()
        for suggestion, _, mtype in fallbacks:
            by_type[mtype] += 1
            for part in (suggestion.fallback_reason or "").split(";"):
                by_reason[part.split(":")[-1]] += 1

        def item(s: AiSuggestion, run_id: int, mtype: str) -> dict[str, Any]:
            return {
                "suggestion_id": s.id,
                "run_id": run_id,
                "row_id": s.match_result_id,
                "type": mtype,
                "model": s.model,
                "prompt_version": s.prompt_version,
                "explanation": s.explanation,
            }

        return {
            "since": since.date().isoformat(),
            "not_helpful": [
                {
                    **item(s, run_id, mtype),
                    "comment": f.comment,
                    "flagged_by": name,
                    "flagged_at": f.created_at,
                }
                for f, s, run_id, mtype, name in flagged
            ],
            "guardrail_overrides": [item(s, run_id, mtype) for s, run_id, mtype in overrides[:200]],
            "fallbacks": {
                "count": len(fallbacks),
                "by_type": dict(by_type.most_common()),
                "by_reason": dict(by_reason.most_common()),
            },
        }
