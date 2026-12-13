"""Sign-in endpoints (SEC-04): sign in, sign out, who am I."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import RequestContext, get_context
from app.api.errors import ApiError
from app.db import get_session
from app.models import Organisation
from app.services import audit
from app.services.auth import COOKIE, authenticate, end_session, start_session, throttle
from app.settings import get_settings

router = APIRouter(tags=["auth"])


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class Me(BaseModel):
    name: str
    email: str
    role: str
    organisation: str
    auth_enabled: bool


def _me(ctx: RequestContext) -> Me:
    return Me(
        name=ctx.user.name,
        email=ctx.user.email,
        role=ctx.user.role,
        organisation=ctx.org.name,
        auth_enabled=get_settings().auth_required,
    )


@router.post("/auth/login", response_model=Me)
def login(
    body: LoginIn,
    response: Response,
    session: Session = Depends(get_session),  # noqa: B008
) -> Me:
    settings = get_settings()
    if not settings.auth_required:
        raise ApiError(409, "AUTH_OFF", "Sign-in is turned off on this server.")
    key = body.email.strip().lower()
    if throttle.blocked(key):
        raise ApiError(429, "TOO_MANY_ATTEMPTS", "Too many failed attempts. Try again later.")
    user = authenticate(session, key, body.password)
    if user is None:
        throttle.failed(key)
        raise ApiError(401, "SIGN_IN_FAILED", "E-mail or password is wrong.")
    throttle.clear(key)
    token, expires = start_session(session, user, settings.session_hours)
    audit.record(session, "SIGNED_IN", org_id=user.org_id, actor=user)
    session.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        expires=expires,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
        path="/api",
    )
    organisation = session.get(Organisation, user.org_id)
    return Me(
        name=user.name,
        email=user.email,
        role=user.role,
        organisation=organisation.name if organisation else "",
        auth_enabled=True,
    )


@router.post("/auth/logout", status_code=204)
def logout(request: Request, ctx: RequestContext = Depends(get_context)) -> Response:  # noqa: B008
    end_session(ctx.session, request.cookies.get(COOKIE))
    audit.record(ctx.session, "SIGNED_OUT", org_id=ctx.org.id, actor=ctx.user)
    ctx.session.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/api")
    return response


@router.get("/auth/me", response_model=Me)
def me(ctx: RequestContext = Depends(get_context)) -> Me:  # noqa: B008
    return _me(ctx)
