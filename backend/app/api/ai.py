"""AI explanation endpoints (arch 9): status, start, retry one row, feedback."""

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, Field

from app.api.deps import RequestContext, get_context, get_import_service
from app.api.matching import Row, get_matching_service
from app.services.ai_suggestions import AiService, run_ai_job
from app.services.imports import ImportService
from app.services.matching import MatchingService
from app.settings import get_settings

router = APIRouter(tags=["ai"])


def get_ai_service(ctx: RequestContext = Depends(get_context)) -> AiService:  # noqa: B008
    return AiService(ctx.session, get_settings(), ctx.org, ctx.user)


Ai = Depends(get_ai_service)
Imports = Depends(get_import_service)
Matching = Depends(get_matching_service)


class AiStatus(BaseModel):
    run_id: int
    enabled: bool
    status: str
    total: int
    done: int
    message: str | None
    prompt_version: str
    model: str | None


class FeedbackIn(BaseModel):
    verdict: Literal["NOT_HELPFUL"] = "NOT_HELPFUL"
    comment: str | None = Field(default=None, max_length=1000)


def start_ai_if_needed(
    ai: AiService, imports: ImportService, run_id: int, background: BackgroundTasks
) -> None:
    """Queue AI for a run and start the background job when there is work."""
    run = imports.get_run(run_id)
    if run.status == "LOCKED":
        return
    if run.sanity_warning and not run.sanity_acknowledged:
        # AI waits until the user continues past the warning (MAT-13).
        if ai.enabled():
            run.ai_status = "WAITING"
            run.ai_message = "AI explanations start after you continue past the warning."
            ai.session.commit()
        return
    if ai.queue(run):
        background.add_task(run_ai_job, run.id, imports.org.id, imports.user.id)


@router.get("/runs/{run_id}/ai", response_model=AiStatus)
def ai_status(run_id: int, imports: ImportService = Imports, ai: AiService = Ai) -> AiStatus:
    return AiStatus(**ai.status(imports.get_run(run_id)))


@router.post("/runs/{run_id}/ai/start", response_model=AiStatus)
def ai_start(
    run_id: int, background: BackgroundTasks, imports: ImportService = Imports, ai: AiService = Ai
) -> AiStatus:
    """Start (or resume after a pause) AI explanations for rows that do not have one yet."""
    start_ai_if_needed(ai, imports, run_id, background)
    return AiStatus(**ai.status(imports.get_run(run_id)))


@router.post("/runs/{run_id}/rows/{row_id}/ai-retry", response_model=Row)
def ai_retry(
    run_id: int,
    row_id: int,
    imports: ImportService = Imports,
    ai: AiService = Ai,
    matching: MatchingService = Matching,
) -> Row:
    run = imports.get_run(run_id)
    ai.retry_row(run, row_id)
    return Row(**matching.serialise_ids([row_id])[0])


@router.post("/suggestions/{suggestion_id}/feedback", status_code=204)
def feedback(suggestion_id: int, body: FeedbackIn, ai: AiService = Ai) -> None:
    ai.feedback(suggestion_id, body.verdict, body.comment)
