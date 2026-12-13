"""Suggestions and decisions (arch 6.7, 7). Decisions are append-only; nothing is overwritten."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.core import utcnow


class AiSuggestion(Base):
    """Explanation and suggested action shown on a row. Phase 3: rule templates only."""

    __tablename__ = "ai_suggestion"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_result_id: Mapped[int] = mapped_column(
        ForeignKey("match_result.id", ondelete="CASCADE"), index=True
    )
    explanation: Mapped[str] = mapped_column(String(1000))
    suggested_action: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(String(500))
    supplier_action_needed: Mapped[str | None] = mapped_column(String(500))
    confidence: Mapped[str | None] = mapped_column(String(10))  # low | medium | high
    confidence_display: Mapped[str] = mapped_column(String(12), default="RULE_BASED")
    source: Mapped[str] = mapped_column(String(10), default="TEMPLATE")  # AI | TEMPLATE
    guardrail_override: Mapped[bool] = mapped_column(Boolean, default=False)
    fallback_reason: Mapped[str | None] = mapped_column(String(200))
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    input_hash: Mapped[str] = mapped_column(String(64))
    # AI calls only: cache key (row facts + prompt version + model) and usage figures.
    ai_input_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    cached_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AiCache(Base):
    """AI answers by (row facts + prompt version + model), kept when rows are rebuilt (AI-15)."""

    __tablename__ = "ai_cache"

    ai_input_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    explanation: Mapped[str] = mapped_column(String(1000))
    reason: Mapped[str] = mapped_column(String(500))
    supplier_action_needed: Mapped[str | None] = mapped_column(String(500))
    confidence: Mapped[str | None] = mapped_column(String(10))
    confidence_display: Mapped[str] = mapped_column(String(12))
    guardrail_override: Mapped[bool] = mapped_column(Boolean, default=False)
    model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SuggestionFeedback(Base):
    """A user marks an explanation "not helpful" (AI-18)."""

    __tablename__ = "suggestion_feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    ai_suggestion_id: Mapped[int] = mapped_column(
        ForeignKey("ai_suggestion.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    verdict: Mapped[str] = mapped_column(String(20))  # NOT_HELPFUL
    comment: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Decision(Base):
    """A user's decision on a row. The row points at its current decision."""

    __tablename__ = "decision"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"), index=True)
    match_result_id: Mapped[int] = mapped_column(
        ForeignKey("match_result.id", ondelete="CASCADE"), index=True
    )
    action: Mapped[str] = mapped_column(String(10))  # ACCEPT|REJECT|PENDING|DEFER|CLEARED
    note: Mapped[str | None] = mapped_column(String(1000))
    followed_suggestion: Mapped[bool] = mapped_column(Boolean)
    kind: Mapped[str] = mapped_column(String(10))  # SINGLE|BULK|PATTERN|UNDO|CARRIED
    batch_id: Mapped[str | None] = mapped_column(String(32), index=True)
    undo_of_batch: Mapped[str | None] = mapped_column(String(32))
    previous_decision_id: Mapped[int | None] = mapped_column(Integer)
    row_version: Mapped[int] = mapped_column(Integer)
    after_unlock: Mapped[bool] = mapped_column(Boolean, default=False)
    decided_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DecisionSnapshot(Base):
    """Decisions saved before results are rebuilt (re-import or re-match), so they can be
    restored on rows that are still the same (DEC-10, IMS-04)."""

    __tablename__ = "decision_snapshot"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"), index=True)
    identity_key: Mapped[str] = mapped_column(String(64), index=True)
    input_hash: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(10))
    note: Mapped[str | None] = mapped_column(String(1000))
    followed_suggestion: Mapped[bool] = mapped_column(Boolean)
    decided_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
