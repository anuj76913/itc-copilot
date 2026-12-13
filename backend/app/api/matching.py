"""Matching endpoints (arch 9): run matching, sanity-warning acknowledgement, grid rows."""

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response, status
from pydantic import BaseModel

from app.api.deps import RequestContext, get_context, get_import_service
from app.db import get_session_factory
from app.models import Organisation, ReconRun, User
from app.services.imports import ImportService
from app.services.matching import MatchingService
from app.settings import get_settings

if TYPE_CHECKING:
    from app.services.ai_suggestions import AiService

log = logging.getLogger(__name__)
router = APIRouter(tags=["matching"])

Status = Literal["GREEN", "AMBER", "RED", "GREY"]


class MatchStatus(BaseModel):
    run_id: int
    status: str
    progress: int
    matched_at: datetime | None
    rule_table_version: str | None
    stats: dict[str, Any]
    sanity_warning: dict[str, Any] | None
    sanity_acknowledged: bool
    error: str | None


class RowInvoice(BaseModel):
    id: int
    side: str
    file_name: str
    source_row_ref: str
    supplier_gstin: str | None
    supplier_name: str | None
    invoice_no_raw: str
    invoice_date: date
    doc_type: str
    portal_section: str | None
    itc_available: bool = True
    reverse_charge: bool = False
    itc_unavailable_reason: str | None = None
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    total_tax: Decimal


class RowDecision(BaseModel):
    id: int
    action: str
    note: str | None
    followed_suggestion: bool
    kind: str
    decided_by: str | None
    decided_at: datetime
    after_unlock: bool = False


class RowSuggestion(BaseModel):
    id: int
    guardrail_override: bool
    fallback_reason: str | None
    model: str | None
    explanation: str
    reason: str
    supplier_action_needed: str | None
    suggested_action: str
    source: str
    confidence: str | None
    confidence_display: str


class RowHint(BaseModel):
    id: int
    hint_type: str
    status: str
    other_row_id: int


class RowDeadline(BaseModel):
    deadline: date
    days_left: int


class RowReminder(BaseModel):
    id: int
    status: str
    created_at: datetime


class Row(BaseModel):
    id: int
    status: Status
    type: str
    rule_action: str
    allowed_actions: list[str]
    matched_via: str | None
    supplier_gstin: str | None
    supplier_name: str | None
    taxable_diff: Decimal | None
    tax_diff: Decimal | None
    portal_lower: bool | None
    needs_review: bool
    row_version: int
    origin: str
    decision: RowDecision | None
    suggestion: RowSuggestion | None
    issues: list[str]
    info: list[str]
    books: list[RowInvoice]
    portal: list[RowInvoice]
    candidates: list[RowInvoice]
    superseded: list[RowInvoice]
    hint: RowHint | None
    can_remind: bool = False
    reminder: RowReminder | None = None
    deadline: RowDeadline | None = None


class IssueDetail(BaseModel):
    type: str
    severity: str
    details: dict[str, Any]


class RowDetail(Row):
    facts: dict[str, Any]
    issue_details: list[IssueDetail]
    decision_history: list[RowDecision | None]


class RowPage(BaseModel):
    total: int
    page: int
    page_size: int
    counts: dict[str, int]
    items: list[Row]


def get_matching_service(ctx: RequestContext = Depends(get_context)) -> MatchingService:  # noqa: B008
    return MatchingService(ctx.session, get_settings(), ctx.org, ctx.user)


Matching = Depends(get_matching_service)


def get_ai_service_for(matching: MatchingService) -> "AiService":
    from app.services.ai_suggestions import AiService

    return AiService(matching.session, get_settings(), matching.org, matching.user)


Imports = Depends(get_import_service)


def run_match_job(run_id: int, org_id: int, user_id: int) -> None:
    """Background matching for large runs (PRF-01), in its own database session."""
    session = get_session_factory()()
    try:
        run = session.get(ReconRun, run_id)
        org = session.get(Organisation, org_id)
        user = session.get(User, user_id)
        if run is None or org is None or user is None:
            return
        service = MatchingService(session, get_settings(), org, user)
        from app.services.ai_suggestions import AiService

        def progress(percent: int) -> None:
            run.match_progress = percent
            session.commit()

        try:
            service.run_matching(run, progress)
            ai = AiService(session, get_settings(), org, user)
            if run.sanity_warning is None and ai.queue(run):
                ai.run_job(run)
        except Exception as exc:  # report the failure on the run instead of losing it
            session.rollback()
            log.exception("matching failed", extra={"run_id": run_id})
            run.status = "IMPORTED"
            run.match_error = f"Matching failed: {type(exc).__name__}"
            session.commit()
    finally:
        session.close()


@router.post("/runs/{run_id}/match", response_model=MatchStatus)
def start_match(
    run_id: int,
    background: BackgroundTasks,
    response: Response,
    imports: ImportService = Imports,
    matching: MatchingService = Matching,
) -> MatchStatus:
    run = imports.get_run(run_id)
    if begin_matching(run, imports, matching, background):
        response.status_code = status.HTTP_202_ACCEPTED
    return MatchStatus(**matching.status(run))


def begin_matching(
    run: ReconRun, imports: ImportService, matching: MatchingService, background: BackgroundTasks
) -> bool:
    """Match now, or in the background for large runs (returns True then); AI follows.
    Shared by the Match button and automatic import."""
    matching.check_ready(run)
    if matching.invoice_count(run) > get_settings().match_background_threshold:
        matching.mark_started(run)
        background.add_task(run_match_job, run.id, imports.org.id, imports.user.id)
        return True
    matching.run_matching(run)
    from app.api.ai import start_ai_if_needed

    start_ai_if_needed(get_ai_service_for(matching), imports, run.id, background)
    return False


@router.get("/runs/{run_id}/match", response_model=MatchStatus)
def match_status(
    run_id: int, imports: ImportService = Imports, matching: MatchingService = Matching
) -> MatchStatus:
    return MatchStatus(**matching.status(imports.get_run(run_id)))


@router.post("/runs/{run_id}/continue", response_model=MatchStatus)
def continue_after_warning(
    run_id: int,
    background: BackgroundTasks,
    imports: ImportService = Imports,
    matching: MatchingService = Matching,
) -> MatchStatus:
    """The user has seen the sanity warning (MAT-13) and continues. AI starts here."""
    from app.api.ai import start_ai_if_needed

    run = imports.get_run(run_id)
    matching.acknowledge(run)
    start_ai_if_needed(get_ai_service_for(matching), imports, run.id, background)
    return MatchStatus(**matching.status(run))


@router.get("/runs/{run_id}/rows", response_model=RowPage)
def list_rows(
    run_id: int,
    status: Status | None = None,
    type: str | None = Query(default=None, max_length=30),  # noqa: A002
    supplier: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    needs_review: bool | None = None,
    needs_action: bool | None = None,
    imports: ImportService = Imports,
    matching: MatchingService = Matching,
) -> RowPage:
    run = imports.get_run(run_id)
    return RowPage(
        **matching.rows(run, status, type, supplier, page, page_size, needs_review, needs_action)
    )


@router.get("/runs/{run_id}/rows/{row_id}", response_model=RowDetail)
def row_detail(
    run_id: int,
    row_id: int,
    imports: ImportService = Imports,
    matching: MatchingService = Matching,
) -> RowDetail:
    return RowDetail(**matching.row_detail(imports.get_run(run_id), row_id))
