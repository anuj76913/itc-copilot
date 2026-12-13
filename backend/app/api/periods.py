"""Month-level endpoints (arch 9; Phase 6): lock / unlock, open items carried from earlier
months, reuse of decisions from the previous version, the audit trail and the export."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.api.deps import RequestContext, get_context, get_import_service, require_admin
from app.api.errors import ApiError
from app.api.schemas import RunOut
from app.models import MatchResult
from app.services import audit
from app.services.export import ExportService
from app.services.imports import ImportService
from app.services.periods import PeriodService
from app.settings import get_settings

router = APIRouter(tags=["periods"])
Imports = Depends(get_import_service)


def get_period_service(ctx: RequestContext = Depends(get_context)) -> PeriodService:  # noqa: B008
    return PeriodService(ctx.session, get_settings(), ctx.org, ctx.user)


Periods = Depends(get_period_service)
Context = Depends(get_context)


class LockIn(BaseModel):
    allow_undecided: bool = False


class LockPreview(BaseModel):
    run_id: int
    status: str
    undecided: int
    to_carry_forward: int
    to_carry_forward_tax: Decimal
    matched_from_earlier: int


class LockOut(LockPreview):
    carried_forward: int
    run: RunOut


class UnlockIn(BaseModel):
    reason: str = Field(min_length=10, max_length=500)


class OpenItemOut(BaseModel):
    id: int
    from_period: str
    mismatch_type: str
    decision: str | None
    status: str
    matched_row_id: int | None
    supplier_gstin: str | None
    supplier_name: str | None
    invoice_no: str
    invoice_date: date
    total_tax: Decimal
    file_name: str


class ReusableOut(BaseModel):
    previous_run_id: int | None
    count: int


class AuditEventOut(BaseModel):
    id: int
    event_type: str
    actor: str | None
    run_id: int | None
    identity_key: str | None
    payload: dict[str, Any]
    created_at: datetime


@router.get("/runs/{run_id}/lock", response_model=LockPreview)
def lock_preview(
    run_id: int, imports: ImportService = Imports, periods: PeriodService = Periods
) -> LockPreview:
    """What locking would do: undecided rows and entries to carry forward."""
    return LockPreview(**periods.lock_preview(imports.get_run(run_id)))


@router.post("/runs/{run_id}/lock", response_model=LockOut)
def lock(
    run_id: int, body: LockIn, imports: ImportService = Imports, periods: PeriodService = Periods
) -> LockOut:
    """Lock the month (DEC-07); its open books entries are carried forward (PER-01)."""
    run = imports.get_run(run_id)
    result = periods.lock(run, body.allow_undecided)
    return LockOut(**result, run=RunOut.model_validate(run))


@router.post("/runs/{run_id}/unlock", response_model=RunOut, dependencies=[Depends(require_admin)])
def unlock(
    run_id: int, body: UnlockIn, imports: ImportService = Imports, periods: PeriodService = Periods
) -> RunOut:
    """Admin only, with a reason (PER-08). Decisions made afterwards are marked."""
    run = imports.get_run(run_id)
    periods.unlock(run, body.reason)
    return RunOut.model_validate(run)


@router.get("/runs/{run_id}/open-items", response_model=list[OpenItemOut])
def open_items(
    run_id: int, imports: ImportService = Imports, periods: PeriodService = Periods
) -> list[OpenItemOut]:
    """Entries carried from earlier months, and whether this month matched them."""
    return [OpenItemOut(**i) for i in periods.open_items(imports.get_run(run_id))]


@router.get("/runs/{run_id}/reusable-decisions", response_model=ReusableOut)
def reusable(
    run_id: int, imports: ImportService = Imports, periods: PeriodService = Periods
) -> ReusableOut:
    """Decisions of the previous version that fit unchanged rows here (PER-07)."""
    run = imports.get_run(run_id)
    return ReusableOut(previous_run_id=run.previous_run_id, count=periods.reusable_count(run))


@router.post("/runs/{run_id}/reuse-decisions", response_model=ReusableOut)
def reuse(
    run_id: int, imports: ImportService = Imports, periods: PeriodService = Periods
) -> ReusableOut:
    run = imports.get_run(run_id)
    return ReusableOut(previous_run_id=run.previous_run_id, count=periods.reuse_decisions(run))


@router.get("/runs/{run_id}/audit", response_model=list[AuditEventOut])
def audit_trail(
    run_id: int,
    row_id: int | None = None,
    event_type: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    imports: ImportService = Imports,
    ctx: RequestContext = Context,
) -> list[AuditEventOut]:
    """Who did what, when (arch 6.10). ``row_id`` follows the row through re-matching by
    its identity."""
    run = imports.get_run(run_id)
    identity = None
    if row_id is not None:
        row = ctx.session.get(MatchResult, row_id)
        if row is None or row.run_id != run.id:
            raise ApiError(404, "not_found", "Row not found.")
        identity = row.identity_key
    found = audit.events(ctx.session, ctx.org.id, run.id, identity, event_type, limit, offset)
    return [
        AuditEventOut(
            id=event.id,
            event_type=event.event_type,
            actor=name,
            run_id=event.run_id,
            identity_key=event.identity_key,
            payload=event.payload,
            created_at=event.created_at,
        )
        for event, name in found
    ]


@router.get("/runs/{run_id}/export")
def export(
    run_id: int, imports: ImportService = Imports, ctx: RequestContext = Context
) -> Response:
    """XLSX with every row, its suggestion, decision and the IMS action to take (IMS-01);
    text cells escaped against formula injection (SEC-02)."""
    run = imports.get_run(run_id)
    name, content = ExportService(ctx.session, get_settings(), ctx.org, ctx.user).export(run)
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
