"""Review endpoints (arch 9): decisions, accept-all-green, undo, corrections, summary, events."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import RequestContext, get_context, get_import_service
from app.api.matching import Row, get_matching_service
from app.services.corrections import CorrectionService
from app.services.decisions import DecisionRequest, DecisionService
from app.services.events import broker
from app.services.imports import ImportService
from app.services.matching import MatchingService

router = APIRouter(tags=["review"])

Imports = Depends(get_import_service)
Matching = Depends(get_matching_service)
DEBOUNCE_SECONDS = 0.3
KEEPALIVE_SECONDS = 15.0


def get_decision_service(ctx: RequestContext = Depends(get_context)) -> DecisionService:  # noqa: B008
    return DecisionService(ctx.session, ctx.org, ctx.user)


Decisions = Depends(get_decision_service)


class DecisionIn(BaseModel):
    row_ids: list[int] = Field(min_length=1, max_length=5000)
    action: Literal["ACCEPT", "REJECT", "PENDING", "DEFER"]
    row_versions: dict[int, int]
    note: str | None = Field(default=None, max_length=1000)
    pattern_confirmed: bool = False


class DecisionOut(BaseModel):
    batch_id: str | None
    rows: list[Row]
    summary: dict[str, Any]


class AcceptGreenIn(BaseModel):
    expected_count: int | None = Field(default=None, ge=0)


class BulkOut(BaseModel):
    count: int
    batch_id: str
    summary: dict[str, Any]


class PairIn(BaseModel):
    invoice_ids: list[int] = Field(min_length=2, max_length=50)
    note: str = Field(max_length=1000)


class HintIn(BaseModel):
    confirm: bool
    note: str | None = Field(default=None, max_length=1000)


class CorrectionOut(BaseModel):
    rows: list[Row]
    summary: dict[str, Any]


def _changed(run_id: int, kind: str, row_ids: list[int] | None = None) -> None:
    broker.publish(run_id, {"type": "changed", "kind": kind, "row_ids": row_ids or []})


@router.post("/runs/{run_id}/decisions", response_model=DecisionOut)
def decide(
    run_id: int,
    body: DecisionIn,
    imports: ImportService = Imports,
    decisions: DecisionService = Decisions,
    matching: MatchingService = Matching,
) -> DecisionOut:
    run = imports.get_run(run_id)
    rows, batch = decisions.decide(
        run,
        DecisionRequest(
            row_ids=body.row_ids,
            action=body.action,
            row_versions=body.row_versions,
            note=body.note,
            pattern_confirmed=body.pattern_confirmed,
        ),
    )
    ids = [r.id for r in rows]
    _changed(run.id, "decision", ids)
    return DecisionOut(
        batch_id=batch,
        rows=[Row(**r) for r in matching.serialise_ids(ids)],
        summary=decisions.summary(run),
    )


@router.post("/runs/{run_id}/decisions/accept-all-green", response_model=BulkOut)
def accept_all_green(
    run_id: int,
    body: AcceptGreenIn,
    imports: ImportService = Imports,
    decisions: DecisionService = Decisions,
) -> BulkOut:
    run = imports.get_run(run_id)
    count, batch = decisions.accept_all_green(run, body.expected_count)
    _changed(run.id, "bulk")
    return BulkOut(count=count, batch_id=batch or "", summary=decisions.summary(run))


@router.post("/runs/{run_id}/decisions/undo", response_model=BulkOut)
def undo(
    run_id: int, imports: ImportService = Imports, decisions: DecisionService = Decisions
) -> BulkOut:
    run = imports.get_run(run_id)
    count, batch = decisions.undo_last_bulk(run)
    _changed(run.id, "undo")
    return BulkOut(count=count, batch_id=batch, summary=decisions.summary(run))


@router.get("/runs/{run_id}/summary")
def summary(
    run_id: int, imports: ImportService = Imports, decisions: DecisionService = Decisions
) -> dict[str, Any]:
    return decisions.summary(imports.get_run(run_id))


def _correction(
    run_id: int,
    ids: list[int],
    matching: MatchingService,
    decisions: DecisionService,
    imports: ImportService,
    background: BackgroundTasks,
) -> CorrectionOut:
    from app.api.ai import start_ai_if_needed
    from app.api.matching import get_ai_service_for

    run = imports.get_run(run_id)
    _changed(run.id, "correction", ids)
    start_ai_if_needed(get_ai_service_for(matching), imports, run.id, background)  # rebuilt rows
    return CorrectionOut(
        rows=[Row(**r) for r in matching.serialise_ids(ids)], summary=decisions.summary(run)
    )


@router.post("/runs/{run_id}/rows/{row_id}/pair", response_model=CorrectionOut)
def pair(
    run_id: int,
    row_id: int,
    body: PairIn,
    background: BackgroundTasks,
    imports: ImportService = Imports,
    matching: MatchingService = Matching,
    decisions: DecisionService = Decisions,
) -> CorrectionOut:
    run = imports.get_run(run_id)
    ids = CorrectionService(matching).pair(run, row_id, body.invoice_ids, body.note)
    return _correction(run_id, ids, matching, decisions, imports, background)


@router.post("/runs/{run_id}/rows/{row_id}/unpair", response_model=CorrectionOut)
def unpair(
    run_id: int,
    row_id: int,
    background: BackgroundTasks,
    imports: ImportService = Imports,
    matching: MatchingService = Matching,
    decisions: DecisionService = Decisions,
) -> CorrectionOut:
    run = imports.get_run(run_id)
    ids = CorrectionService(matching).unpair(run, row_id)
    return _correction(run_id, ids, matching, decisions, imports, background)


@router.post("/runs/{run_id}/hints/{hint_id}", response_model=CorrectionOut)
def resolve_hint(
    run_id: int,
    hint_id: int,
    body: HintIn,
    background: BackgroundTasks,
    imports: ImportService = Imports,
    matching: MatchingService = Matching,
    decisions: DecisionService = Decisions,
) -> CorrectionOut:
    run = imports.get_run(run_id)
    ids = CorrectionService(matching).resolve_hint(run, hint_id, body.confirm, body.note)
    return _correction(run_id, ids, matching, decisions, imports, background)


@router.get("/runs/{run_id}/rows/{row_id}/pair-candidates", response_model=list[Row])
def pair_candidates(
    run_id: int,
    row_id: int,
    imports: ImportService = Imports,
    matching: MatchingService = Matching,
) -> list[Row]:
    run = imports.get_run(run_id)
    rows = CorrectionService(matching).pair_candidates(run, row_id)
    return [Row(**r) for r in matching.serialise_ids([r.id for r in rows])]


@router.get("/runs/{run_id}/events")
async def events(
    run_id: int,
    request: Request,
    limit: int | None = Query(default=None, ge=1, le=100, include_in_schema=False),
    imports: ImportService = Imports,
) -> StreamingResponse:
    """Server-sent events. Clients reload the summary and rows on each event; on reconnect
    they reload everything (PRF-05). ``limit`` closes the stream after N events (tests)."""
    imports.get_run(run_id)

    async def stream() -> AsyncIterator[str]:
        queue = broker.subscribe(run_id)
        sent = 0
        try:
            yield f"event: ready\ndata: {json.dumps({'run_id': run_id})}\n\n"
            sent += 1
            while limit is None or sent < limit:
                if await request.is_disconnected():
                    break
                try:
                    first = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                await asyncio.sleep(DEBOUNCE_SECONDS)
                kinds = {first["kind"]}
                row_ids = set(first["row_ids"])
                while not queue.empty():
                    extra = queue.get_nowait()
                    kinds.add(extra["kind"])
                    row_ids.update(extra["row_ids"])
                payload = {"kinds": sorted(kinds), "row_ids": sorted(row_ids)}
                yield f"event: changed\ndata: {json.dumps(payload)}\n\n"
                sent += 1
        finally:
            broker.unsubscribe(run_id, queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
