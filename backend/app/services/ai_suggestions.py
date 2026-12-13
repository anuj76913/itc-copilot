"""AI explanations for Amber and Red rows (arch 8.2, 8.7; Phase 4).

Runs in the background after matching (or after the user continues past a sanity
warning). Groq calls run on a small thread pool; all database writes happen on the job's
own thread. Results are cached by (row facts + prompt version + model), so re-runs and
identical rows in later months cost nothing (AI-15).
"""

import hashlib
import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.client import AiUnavailable, DailyLimitReached, Explainer, ExplainResult, Template
from app.ai.facts import build_facts
from app.ai.prompt import PROMPT_VERSION
from app.api.errors import ApiError
from app.models import (
    AiCache,
    AiSuggestion,
    MatchResult,
    Organisation,
    ReconRun,
    SuggestionFeedback,
    User,
)
from app.services import audit
from app.services.events import broker
from app.services.matching import MatchingService
from app.services.periods import ensure_writable
from app.settings import Settings

log = logging.getLogger(__name__)

AI_STATUSES = ("AMBER", "RED")
PUBLISH_EVERY = 10
PAUSED_MESSAGE = (
    "AI explanations are paused: today's Groq limit is used up. Rule-based explanations "
    "are shown meanwhile; start AI again later to fill in the rest."
)


def make_explainer(settings: Settings) -> Explainer:
    """Factory, replaced in tests with a fake Groq client."""
    return Explainer(settings)


def ai_cache_key(row: MatchResult, model: str) -> str:
    return hashlib.sha256(f"{row.input_hash}|{PROMPT_VERSION}|{model}".encode()).hexdigest()


class AiService:
    def __init__(self, session: Session, settings: Settings, org: Organisation, user: User) -> None:
        self.session = session
        self.settings = settings
        self.org = org
        self.user = user
        self.matching = MatchingService(session, settings, org, user)

    # --- state -----------------------------------------------------------------------

    def enabled(self) -> bool:
        key = self.settings.groq_api_key.get_secret_value() if self.settings.groq_api_key else ""
        return self.settings.ai_enabled and bool(key)

    def status(self, run: ReconRun) -> dict[str, Any]:
        return {
            "run_id": run.id,
            "enabled": self.enabled(),
            "status": run.ai_status,
            "total": run.ai_total,
            "done": run.ai_done,
            "message": run.ai_message,
            "prompt_version": PROMPT_VERSION,
            "model": self.settings.groq_primary_model if self.enabled() else None,
        }

    def _candidates(self, run: ReconRun) -> list[MatchResult]:
        return list(
            self.session.scalars(
                select(MatchResult)
                .where(MatchResult.run_id == run.id, MatchResult.status.in_(AI_STATUSES))
                .order_by(MatchResult.sort_key, MatchResult.id)
            )
        )

    def _attempted(self, row_ids: list[int]) -> set[str]:
        if not row_ids:
            return set()
        return {
            key
            for key in self.session.scalars(
                select(AiSuggestion.ai_input_hash).where(
                    AiSuggestion.match_result_id.in_(row_ids),
                    AiSuggestion.ai_input_hash.is_not(None),
                )
            )
            if key
        }

    def queue(self, run: ReconRun) -> bool:
        """Mark the run for AI. Returns False (and says why) when AI is off."""
        if not self.enabled():
            run.ai_status = "OFF"
            run.ai_message = "AI is off: rule-based explanations are shown."
            self.session.commit()
            return False
        if run.status != "MATCHED":
            return False
        model = self.settings.groq_primary_model
        rows = self._candidates(run)
        attempted = self._attempted([r.id for r in rows])
        todo = [r for r in rows if ai_cache_key(r, model) not in attempted]
        run.ai_total = len(rows)
        run.ai_done = len(rows) - len(todo)
        run.ai_status = "QUEUED" if todo else "DONE"
        run.ai_message = None
        self.session.commit()
        return bool(todo)

    # --- the job ---------------------------------------------------------------------

    def run_job(self, run: ReconRun, only_row_ids: list[int] | None = None) -> None:
        try:
            explainer = make_explainer(self.settings)
        except AiUnavailable as exc:
            self._finish(run, "FAILED", f"AI could not start: {exc}.")
            return
        model = explainer.primary_model
        rows = self._candidates(run)
        if only_row_ids is not None:
            rows = [r for r in rows if r.id in set(only_row_ids)]
        attempted = self._attempted([r.id for r in rows]) if only_row_ids is None else set()
        rows = [r for r in rows if ai_cache_key(r, model) not in attempted]
        run.ai_status = "RUNNING"
        self.session.commit()
        self._publish(run, "ai", [])

        jobs = []
        for row in rows:
            key = ai_cache_key(row, model)
            cached = self.session.get(AiCache, key)
            if cached is not None:
                self._store_copy(row, cached, key)
                run.ai_done += 1
                continue
            jobs.append((row, key))
        self.session.commit()

        facts_by_row = self._facts([row for row, _ in jobs])
        templates = self._templates([row.id for row, _ in jobs])
        pending: list[int] = []
        status, message = "DONE", None
        with ThreadPoolExecutor(max_workers=self.settings.ai_concurrency) as pool:
            futures: dict[Future[ExplainResult], tuple[MatchResult, str]] = {
                pool.submit(
                    explainer.explain,
                    facts_by_row[row.id],
                    row.rule_action,
                    templates[row.id],
                    row.id,
                ): (row, key)
                for row, key in jobs
            }
            for future in as_completed(futures):
                row, key = futures[future]
                try:
                    result = future.result()
                except DailyLimitReached:
                    status, message = "PAUSED", PAUSED_MESSAGE
                    pool.shutdown(wait=False, cancel_futures=True)
                    break
                except AiUnavailable as exc:
                    status, message = "FAILED", f"AI stopped: {exc}."
                    pool.shutdown(wait=False, cancel_futures=True)
                    break
                except Exception:  # one bad row must not stop the run; template stays
                    log.exception("ai row failed", extra={"row_id": row.id})
                    continue
                self._store(row, result, templates[row.id], key)
                run.ai_done += 1
                pending.append(row.id)
                if len(pending) >= PUBLISH_EVERY:
                    self.session.commit()
                    self._publish(run, "ai", pending)
                    pending = []
        self.session.commit()
        if pending:
            self._publish(run, "ai", pending)
        self._finish(run, status, message)

    def retry_row(self, run: ReconRun, row_id: int) -> None:
        """User asks for a fresh AI explanation of one row (no cache)."""
        ensure_writable(run)
        if not self.enabled():
            raise ApiError(409, "AI_OFF", "AI explanations are turned off.")
        row = self.session.get(MatchResult, row_id)
        if row is None or row.run_id != run.id:
            raise ApiError(404, "not_found", "Row not found.")
        if row.status not in AI_STATUSES:
            raise ApiError(409, "AI_NOT_NEEDED", "Only rows that need review get AI explanations.")
        try:
            explainer = make_explainer(self.settings)
            key = ai_cache_key(row, explainer.primary_model)
            template = self._templates([row.id])[row.id]
            result = explainer.explain(
                self._facts([row])[row.id], row.rule_action, template, row.id
            )
        except DailyLimitReached as exc:
            raise ApiError(429, "AI_PAUSED", PAUSED_MESSAGE) from exc
        except AiUnavailable as exc:
            raise ApiError(503, "AI_UNAVAILABLE", f"AI is not available: {exc}.") from exc
        self._store(row, result, template, key)
        self.session.commit()
        self._publish(run, "ai", [row.id])

    def feedback(self, suggestion_id: int, verdict: str, comment: str | None) -> None:
        suggestion = self.session.get(AiSuggestion, suggestion_id)
        if suggestion is None:
            raise ApiError(404, "not_found", "Suggestion not found.")
        row = self.session.get(MatchResult, suggestion.match_result_id)
        run = self.session.get(ReconRun, row.run_id) if row else None
        if run is None or run.org_id != self.org.id:
            raise ApiError(404, "not_found", "Suggestion not found.")
        self.session.add(
            SuggestionFeedback(
                ai_suggestion_id=suggestion.id,
                user_id=self.user.id,
                verdict=verdict,
                comment=(comment or "").strip()[:1000] or None,
            )
        )
        self.session.commit()

    # --- helpers ---------------------------------------------------------------------

    def _facts(self, rows: list[MatchResult]) -> dict[int, dict[str, Any]]:
        if not rows:
            return {}
        serialised = {
            r["id"]: r for r in self.matching.serialise_ids([r.id for r in rows], detailed=True)
        }
        others = [s["hint"]["other_row_id"] for s in serialised.values() if s.get("hint")]
        other_rows = {r["id"]: r for r in self.matching.serialise_ids(others)} if others else {}
        return {
            row_id: build_facts(
                row, other_rows.get(row["hint"]["other_row_id"]) if row.get("hint") else None
            )
            for row_id, row in serialised.items()
        }

    def _templates(self, row_ids: list[int]) -> dict[int, Template]:
        out: dict[int, Template] = {}
        for suggestion in self.session.scalars(
            select(AiSuggestion)
            .where(AiSuggestion.match_result_id.in_(row_ids), AiSuggestion.source == "TEMPLATE")
            .order_by(AiSuggestion.id)
        ):
            out.setdefault(
                suggestion.match_result_id,
                Template(
                    suggestion.explanation, suggestion.reason, suggestion.supplier_action_needed
                ),
            )
        for row_id in row_ids:
            out.setdefault(row_id, Template("See the row details.", "Review this row.", None))
        return out

    def _store(self, row: MatchResult, result: ExplainResult, template: Template, key: str) -> None:
        checked = result.checked
        if checked is None:
            suggestion = AiSuggestion(
                match_result_id=row.id,
                explanation=template.explanation,
                suggested_action=row.rule_action,
                reason=template.reason,
                supplier_action_needed=template.supplier_action_needed,
                confidence_display="RULE_BASED",
                source="TEMPLATE",
                fallback_reason=result.fallback_reason,
                prompt_version=PROMPT_VERSION,
                input_hash=row.input_hash,
                ai_input_hash=key,
            )
        else:
            suggestion = AiSuggestion(
                match_result_id=row.id,
                explanation=checked.explanation[:1000],
                suggested_action=checked.suggested_action,
                reason=checked.reason[:500],
                supplier_action_needed=(checked.supplier_action_needed or None),
                confidence=checked.confidence,
                confidence_display=checked.confidence_display,
                source="AI",
                guardrail_override=checked.guardrail_override,
                model=result.model,
                prompt_version=PROMPT_VERSION,
                input_hash=row.input_hash,
                ai_input_hash=key,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                cached_tokens=result.cached_tokens,
                latency_ms=result.latency_ms,
            )
            cache = self.session.get(AiCache, key) or AiCache(ai_input_hash=key)
            cache.explanation = suggestion.explanation
            cache.reason = suggestion.reason
            cache.supplier_action_needed = suggestion.supplier_action_needed
            cache.confidence = suggestion.confidence
            cache.confidence_display = suggestion.confidence_display
            cache.guardrail_override = suggestion.guardrail_override
            cache.model = suggestion.model
            self.session.add(cache)
        self.session.add(suggestion)
        self._audit(row, suggestion)

    def _audit(self, row: MatchResult, suggestion: AiSuggestion) -> None:
        """AI suggestion created (model, prompt version, input hash) and any guardrail
        override (arch 6.10)."""
        for event in ("AI_SUGGESTION", "GUARDRAIL_OVERRIDE"):
            if event == "GUARDRAIL_OVERRIDE" and not suggestion.guardrail_override:
                continue
            audit.record(
                self.session, event, org_id=self.org.id, actor=None, run_id=row.run_id,
                identity_key=row.identity_key, row_id=row.id, source=suggestion.source,
                model=suggestion.model, prompt_version=suggestion.prompt_version,
                input_hash=suggestion.input_hash, ai_input_hash=suggestion.ai_input_hash,
                suggested_action=suggestion.suggested_action,
                fallback_reason=suggestion.fallback_reason,
            )  # fmt: skip

    def _store_copy(self, row: MatchResult, cached: AiCache, key: str) -> None:
        suggestion = AiSuggestion(
            match_result_id=row.id,
            explanation=cached.explanation,
            suggested_action=row.rule_action,
            reason=cached.reason,
            supplier_action_needed=cached.supplier_action_needed,
            confidence=cached.confidence,
            confidence_display=cached.confidence_display,
            source="AI",
            guardrail_override=cached.guardrail_override,
            model=cached.model,
            prompt_version=PROMPT_VERSION,
            input_hash=row.input_hash,
            ai_input_hash=key,
            tokens_in=0,
            tokens_out=0,
            latency_ms=0,
        )
        self.session.add(suggestion)
        self._audit(row, suggestion)

    def _finish(self, run: ReconRun, status: str, message: str | None) -> None:
        run.ai_status = status
        run.ai_message = message
        self.session.commit()
        self._publish(run, "ai_paused" if status == "PAUSED" else "ai", [])
        log.info("ai run finished", extra={"run_id": run.id, "status": status, "done": run.ai_done})

    @staticmethod
    def _publish(run: ReconRun, kind: str, row_ids: list[int]) -> None:
        broker.publish(run.id, {"type": "changed", "kind": kind, "row_ids": row_ids})


def run_ai_job(
    run_id: int,
    org_id: int,
    user_id: int,
    session_factory: Callable[[], Session] | None = None,
    settings: Settings | None = None,
) -> None:
    """Background entry point: own session, never raises."""
    from app.db import get_session_factory
    from app.settings import get_settings

    session = (session_factory or get_session_factory())()
    try:
        run = session.get(ReconRun, run_id)
        org = session.get(Organisation, org_id)
        user = session.get(User, user_id)
        if run is None or org is None or user is None:
            return
        service = AiService(session, settings or get_settings(), org, user)
        try:
            service.run_job(run)
        except Exception:
            session.rollback()
            log.exception("ai job failed", extra={"run_id": run_id})
            run.ai_status = "FAILED"
            run.ai_message = "AI explanations failed; rule-based explanations are shown."
            session.commit()
    finally:
        session.close()
