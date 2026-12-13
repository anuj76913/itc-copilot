"""Request context: the current organisation and user (SEC-04).

With sign-in on (always in staging and production), the session cookie decides the user;
changing requests must also carry the ``X-ITC-Client`` header, which a cross-site form or
image cannot send (CSRF). With sign-in off (local single-user use, tests and the public
demo), every request runs as one default admin in a default organisation, created on first use.
Every query is scoped by the user's ``org_id`` either way.
"""

from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.db import get_session
from app.models import Organisation, User
from app.services.auth import COOKIE, CSRF_HEADER, user_for_token
from app.services.imports import ImportService
from app.settings import get_settings

DEFAULT_ORG_NAME = "Default organisation"
DEFAULT_USER_EMAIL = "local.user@itc-copilot.invalid"


@dataclass
class RequestContext:
    session: Session
    org: Organisation
    user: User


SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def get_context(
    request: Request,
    session: Session = Depends(get_session),  # noqa: B008
) -> Iterator[RequestContext]:
    if get_settings().auth_required:
        user = user_for_token(session, request.cookies.get(COOKIE))
        if user is None:
            raise ApiError(401, "NOT_SIGNED_IN", "Please sign in.")
        if request.method not in SAFE_METHODS and not request.headers.get(CSRF_HEADER):
            raise ApiError(403, "CSRF_HEADER_MISSING", "This request was not sent by the app.")
    else:
        user = _default_user(session)
    organisation = session.get(Organisation, user.org_id)
    if organisation is None:  # pragma: no cover - foreign key guarantees it
        raise RuntimeError("user without organisation")
    yield RequestContext(session, organisation, user)


def require_admin(ctx: RequestContext = Depends(get_context)) -> RequestContext:  # noqa: B008
    if ctx.user.role != "ADMIN":
        raise ApiError(403, "ADMIN_ONLY", "Only an admin can do this.")
    return ctx


def _default_user(session: Session) -> User:
    user = session.scalars(select(User).where(User.email == DEFAULT_USER_EMAIL)).first()
    if user is None:
        demo = get_settings().app_env == "demo"
        org_name = "Demo Traders" if demo else DEFAULT_ORG_NAME
        org = Organisation(name=org_name, buyer_gstins=[], settings={})
        session.add(org)
        session.flush()
        name = "Demo user" if demo else "Local user"
        user = User(org_id=org.id, name=name, email=DEFAULT_USER_EMAIL, role="ADMIN")
        session.add(user)
        session.commit()
    return user


def get_import_service(
    ctx: RequestContext = Depends(get_context),  # noqa: B008
) -> ImportService:
    return ImportService(ctx.session, get_settings(), ctx.org, ctx.user)
