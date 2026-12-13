"""Sample data endpoints: list, download, and load a sample month in one click."""

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.api.deps import RequestContext, get_context, get_import_service
from app.api.matching import begin_matching
from app.services.imports import ImportService
from app.services.matching import MatchingService
from app.services.samples import SampleService
from app.settings import get_settings

router = APIRouter(tags=["samples"])
Context = Depends(get_context)
Imports = Depends(get_import_service)


class LoadedOut(BaseModel):
    run_ids: list[int]
    open_run_id: int
    message: str


@router.get("/samples")
def list_samples(ctx: RequestContext = Context) -> dict[str, Any]:
    """Sample sets with their files; empty when samples are off on this server."""
    _ = ctx
    if not get_settings().samples_enabled:
        return {"enabled": False, "sets": []}
    return {"enabled": True, "sets": SampleService(get_settings()).describe()}


@router.get("/samples/{set_id}/{file_name}")
def download_sample(set_id: str, file_name: str, ctx: RequestContext = Context) -> FileResponse:
    _ = ctx
    path = SampleService(get_settings()).path_of(set_id, file_name)
    return FileResponse(path, filename=file_name, media_type="application/octet-stream")


@router.post("/samples/{set_id}/load", response_model=LoadedOut)
def load_sample(
    set_id: str,
    background: BackgroundTasks,
    imports: ImportService = Imports,
    ctx: RequestContext = Context,
) -> LoadedOut:
    """Create the sample month(s), import the files and run matching."""
    settings = get_settings()
    runs = SampleService(settings).load(set_id, imports, ctx.session)
    matching = MatchingService(ctx.session, settings, ctx.org, ctx.user)
    for run in runs:
        begin_matching(run, imports, matching, background)
    message = (
        "Loaded November 2026 and matched it."
        if len(runs) == 1
        else "Loaded October and November 2026. Decide and lock October, then open November."
    )
    return LoadedOut(run_ids=[r.id for r in runs], open_run_id=runs[0].id, message=message)
