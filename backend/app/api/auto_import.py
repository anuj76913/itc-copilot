"""Automatic import endpoints (Phase 8): the pickup agent's upload, and import tokens.

The agent authenticates with ``Authorization: Bearer itc_...`` (an import token). Tokens
work only here: every other endpoint ignores them. Token management needs an admin.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import RequestContext, require_admin
from app.api.errors import ApiError
from app.api.matching import begin_matching
from app.api.runs import _read_limited
from app.db import get_session
from app.models import ImportToken, Organisation, User
from app.services import audit
from app.services.auto_import import AutoImportService, find_token
from app.services.imports import ImportService
from app.services.matching import MatchingService
from app.settings import get_settings

router = APIRouter(tags=["auto-import"])


@dataclass
class AgentContext:
    session: Session
    org: Organisation
    user: User
    token: ImportToken


def get_agent_context(
    request: Request,
    session: Session = Depends(get_session),  # noqa: B008
) -> Iterator[AgentContext]:
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value:
        raise ApiError(401, "TOKEN_REQUIRED", "Send an import token: Authorization: Bearer itc_...")
    token = find_token(session, value.strip())
    if token is None:
        raise ApiError(401, "TOKEN_INVALID", "This import token is not valid or was revoked.")
    user = session.get(User, token.created_by)
    org = session.get(Organisation, token.org_id)
    if user is None or org is None or not user.active or user.org_id != org.id:
        raise ApiError(401, "TOKEN_INVALID", "This import token's owner is no longer active.")
    token.last_used_at = datetime.now(UTC)
    session.commit()
    yield AgentContext(session, org, user, token)


Agent = Depends(get_agent_context)
Admin = Depends(require_admin)


class AutoImportOut(BaseModel):
    run_id: int
    buyer_gstin: str
    period: str
    version: int
    run_created: bool
    kind: str
    file_id: int
    result: Literal["ADDED", "REPLACED", "UNCHANGED"]
    needs_mapping: bool
    invoices: int | None
    invalid_rows: int | None
    match_status: str | None = None
    match_message: str | None = None


class PingOut(BaseModel):
    organisation: str
    token: str
    buyer_gstins: list[str]


@router.get("/auto-import/ping", response_model=PingOut)
def ping(agent: AgentContext = Agent) -> PingOut:
    """Lets the agent check its URL and token."""
    return PingOut(
        organisation=agent.org.name,
        token=agent.token.name,
        buyer_gstins=list(agent.org.buyer_gstins or []),
    )


@router.post("/auto-import", response_model=AutoImportOut)
async def auto_import(
    background: BackgroundTasks,
    file: UploadFile = File(),  # noqa: B008
    kind: Literal["PURCHASE_REGISTER", "GSTR2B"] | None = Form(default=None),  # noqa: B008
    buyer_gstin: str | None = Form(default=None, max_length=20),  # noqa: B008
    period: str | None = Form(default=None, max_length=7),  # noqa: B008
    match: bool = Form(default=False),  # noqa: B008
    agent: AgentContext = Agent,
) -> AutoImportOut:
    """Put an exported file into its month (created if needed) and, with ``match``, run
    matching when both files are ready."""
    data = await _read_limited(file)
    settings = get_settings()
    service = AutoImportService(agent.session, settings, agent.org, agent.user, agent.token)
    result = service.import_file(file.filename or "upload", data, kind, buyer_gstin, period)
    out = AutoImportOut(**result)
    if match and not out.needs_mapping:
        imports = ImportService(agent.session, settings, agent.org, agent.user)
        matching = MatchingService(agent.session, settings, agent.org, agent.user)
        run = imports.get_run(out.run_id)
        if out.result == "UNCHANGED" and run.status in ("MATCHED", "MATCHING"):
            out.match_message = "Nothing changed; matching was not run again."
        else:
            try:
                begin_matching(run, imports, matching, background)
            except ApiError as exc:  # e.g. the other file has not arrived yet
                out.match_message = exc.message
        out.match_status = run.status
    return out


class TokenIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)


class TokenOut(BaseModel):
    id: int
    name: str
    prefix: str
    created_by: str | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class NewTokenOut(TokenOut):
    token: str  # shown once


def _token_out(token: ImportToken, creator: str | None) -> TokenOut:
    return TokenOut(
        id=token.id,
        name=token.name,
        prefix=token.prefix,
        created_by=creator,
        created_at=token.created_at,
        last_used_at=token.last_used_at,
        revoked_at=token.revoked_at,
    )


@router.get("/import-tokens", response_model=list[TokenOut])
def list_tokens(ctx: RequestContext = Admin) -> list[TokenOut]:
    rows = ctx.session.execute(
        select(ImportToken, User.name)
        .join(User, User.id == ImportToken.created_by)
        .where(ImportToken.org_id == ctx.org.id)
        .order_by(ImportToken.id.desc())
    ).all()
    return [_token_out(token, name) for token, name in rows]


@router.post("/import-tokens", response_model=NewTokenOut, status_code=201)
def create_token(body: TokenIn, ctx: RequestContext = Admin) -> NewTokenOut:
    """The token is shown once; only its hash is kept."""
    token, secret = AutoImportService.create_token(ctx.session, ctx.org, ctx.user, body.name)
    return NewTokenOut(**_token_out(token, ctx.user.name).model_dump(), token=secret)


@router.delete("/import-tokens/{token_id}", status_code=204)
def revoke_token(token_id: int, ctx: RequestContext = Admin) -> Response:
    token = ctx.session.get(ImportToken, token_id)
    if token is None or token.org_id != ctx.org.id:
        raise ApiError(404, "not_found", "Token not found.")
    if token.revoked_at is None:
        token.revoked_at = datetime.now(UTC)
        audit.record(
            ctx.session,
            "IMPORT_TOKEN_REVOKED",
            org_id=ctx.org.id,
            actor=ctx.user,
            token_id=token.id,
            token_name=token.name,
        )
        ctx.session.commit()
    return Response(status_code=204)
