"""Pilot dashboard endpoints (arch 12; Phase 7): metrics, weekly AI review, organisation.

Admin only: the figures cover the whole organisation.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import RequestContext, get_context, require_admin
from app.services import audit
from app.services.metrics import MetricsService
from app.settings import get_settings

router = APIRouter(tags=["metrics"])
Admin = Depends(require_admin)


def _start(day: date | None, default_days: int | None) -> datetime | None:
    if day is not None:
        return datetime(day.year, day.month, day.day, tzinfo=UTC)
    if default_days is None:
        return None
    return datetime.now(UTC) - timedelta(days=default_days)


@router.get("/metrics")
def metrics(since: date | None = None, ctx: RequestContext = Admin) -> dict[str, Any]:
    """Success metrics (time to reconcile, suggestions followed, ITC recovered after
    reminders) and operational metrics, for runs created since a date (default: all)."""
    service = MetricsService(ctx.session, ctx.org.id)
    return service.dashboard(_start(since, None), get_settings().groq_secondary_model)


@router.get("/metrics/ai-review")
def ai_review(since: date | None = None, ctx: RequestContext = Admin) -> dict[str, Any]:
    """Weekly review: "not helpful" flags, guardrail overrides and fallbacks (default: the
    last 7 days)."""
    start = _start(since, 7) or datetime.now(UTC) - timedelta(days=7)
    return MetricsService(ctx.session, ctx.org.id).ai_review(start)


class OrganisationOut(BaseModel):
    name: str
    buyer_gstins: list[str]


class OrganisationIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)


@router.get("/organisation", response_model=OrganisationOut)
def organisation(ctx: RequestContext = Depends(get_context)) -> OrganisationOut:  # noqa: B008
    return OrganisationOut(name=ctx.org.name, buyer_gstins=list(ctx.org.buyer_gstins or []))


@router.patch("/organisation", response_model=OrganisationOut)
def update_organisation(body: OrganisationIn, ctx: RequestContext = Admin) -> OrganisationOut:
    """The business name shown to suppliers in reminders (pilot onboarding)."""
    ctx.org.name = body.name.strip()
    audit.record(ctx.session, "ORGANISATION_UPDATED", org_id=ctx.org.id, actor=ctx.user)
    ctx.session.commit()
    return OrganisationOut(name=ctx.org.name, buyer_gstins=list(ctx.org.buyer_gstins or []))
