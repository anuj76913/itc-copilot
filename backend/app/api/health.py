from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.db import database_is_reachable
from app.settings import get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    environment: str
    database: Literal["ok", "unreachable"]
    ai_enabled: bool


@router.get("/health", response_model=HealthResponse)
def health(response: Response) -> HealthResponse:
    settings = get_settings()
    db_ok = database_is_reachable()
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        version=settings.app_version,
        environment=settings.app_env,
        database="ok" if db_ok else "unreachable",
        ai_enabled=settings.ai_enabled,
    )
