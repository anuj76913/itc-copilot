"""FastAPI application factory."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request, Response

from app.api import (
    ai,
    auth,
    auto_import,
    health,
    matching,
    metrics,
    periods,
    reminders,
    review,
    runs,
    samples,
)
from app.api.errors import register_error_handlers
from app.frontend import mount_frontend, page_headers
from app.logging_config import configure_logging
from app.settings import Settings, get_settings


def check_settings(settings: Settings) -> None:
    """Refuse to start a shared environment without sign-in (SEC-04), and a public demo
    that could spend the AI key or show anything but sample data."""
    if settings.app_env in ("staging", "production") and not settings.auth_required:
        raise RuntimeError("AUTH_ENABLED must be on in staging and production.")
    if settings.app_env == "demo":
        if settings.ai_enabled:
            raise RuntimeError(
                "AI_ENABLED must be off in demo: anyone with the link could use the Groq key."
            )
        if not settings.samples_enabled:
            raise RuntimeError("DEMO_SAMPLES must be on in demo: it is for sample data only.")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    check_settings(settings)

    app = FastAPI(
        title="ITC Copilot API",
        version=settings.app_version,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    register_error_handlers(app)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        path = request.url.path
        if path.startswith("/api"):
            if not path.startswith("/api/docs"):
                response.headers.setdefault("Cache-Control", "no-store")
                response.headers.setdefault(
                    "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
                )
        elif settings.frontend_dist:
            for key, value in page_headers(path).items():
                response.headers.setdefault(key, value)
        if settings.secure_cookies:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    for module in (
        health,
        auth,
        runs,
        matching,
        review,
        ai,
        reminders,
        periods,
        metrics,
        auto_import,
        samples,
    ):
        app.include_router(module.router, prefix="/api")
    if settings.frontend_dist:  # pages from the same server (Render; deployment-plan C1)
        mount_frontend(app, Path(settings.frontend_dist))
    return app


app = create_app()
