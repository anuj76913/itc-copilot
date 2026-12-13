"""Serve the built React app from the API server (deployment-plan.md, change C1).

On Render the pages and the API share one address: the sign-in cookie (SameSite=Strict,
path /api), the X-ITC-Client header check and live updates all assume one origin. Locally
and in Docker Compose the pages come from Vite / nginx instead and this stays off.

Registered after the API routers, so every /api route wins. Unknown /api paths still get
the JSON 404 (never the app page).
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.errors import ApiError

# Pages: own scripts and styles only; API calls and live updates to this origin only.
PAGE_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
IMMUTABLE = "public, max-age=31536000, immutable"  # Vite file names contain a content hash


def mount_frontend(app: FastAPI, dist: Path) -> None:
    root = dist.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"FRONTEND_DIST has no index.html: {root}")
    if (root / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise ApiError(404, "not_found", "Not Found")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and root in candidate.parents:
            return FileResponse(candidate)  # favicon, robots.txt and other public files
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def page_headers(path: str) -> dict[str, str]:
    """Headers for responses that are not API responses."""
    if path.startswith("/assets/"):
        return {"Cache-Control": IMMUTABLE}
    return {"Content-Security-Policy": PAGE_CSP}
