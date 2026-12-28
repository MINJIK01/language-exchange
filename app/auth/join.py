"""Invite-code signup. register() does not check the code; the routes do."""

import hmac
from collections.abc import Callable, Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response

from app.auth import service
from app.auth.session import optional_user, set_session_cookie
from app.core.clock import Clock
from app.core.config import Settings
from app.core.db import Database, Statement, Value
from app.core.deps import get_clock, get_db, get_settings
from app.core.i18n import pick_language
from app.core.templating import render

router = APIRouter()


def _form(request: Request, code: str, name: str = "", error: str | None = None, status=200):
    context = {"code": code, "name": name, "error": error}
    return render(request, "auth/join.html", context, status_code=status)


def _bad_code(request: Request) -> Response:
    context = {"title": "auth.join.bad_code.title", "body": "auth.join.bad_code.body"}
    return render(request, "error.html", context, status_code=404)


def _code_ok(settings: Settings, code: str) -> bool:
    return hmac.compare_digest(code.encode(), settings.invite_code.encode())


def register(
    request: Request,
    db: Database,
    clock: Clock,
    settings: Settings,
    name: str,
    password: str,
    timezone: str | None,
    code: str = "",
    *,
    extra: Sequence[Statement] = (),
    success_url: str = "/",
    form: Callable[..., Response] | None = None,
) -> Response:
    """Create the user and log them in, or re-show the form with an error. No code check.

    `extra` statements are created together with the user (see service.create_user), `form`
    replaces the join form as (request, name, error, status) and `success_url` is where to go.
    """
    show = form or (lambda request, name, error, status: _form(request, code, name, error, status))
    lang = pick_language(request.headers.get("accept-language"))
    try:
        user = service.create_user(
            db,
            clock,
            name,
            password,
            lang=lang,
            timezone=service.valid_timezone(timezone),
            extra=extra,
        )
    except service.InvalidName:
        return show(request, name, "auth.join.invalid_name", 400)
    except service.InvalidPassword:
        return show(request, name, "auth.join.invalid_password", 400)
    except service.DuplicateName:
        return show(request, name, "auth.join.duplicate", 400)
    response = RedirectResponse(success_url, status_code=303)
    set_session_cookie(response, request, settings, clock, user)
    return response


@router.get("/join/{code}")
def join_form(
    request: Request,
    code: str,
    settings: Annotated[Settings, Depends(get_settings)],
    user: Annotated[dict[str, Value] | None, Depends(optional_user)],
) -> Response:
    if not _code_ok(settings, code):
        return _bad_code(request)
    if user is not None:
        return RedirectResponse("/", status_code=303)
    return _form(request, code)


@router.post("/join/{code}")
def join(
    request: Request,
    code: str,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
    user: Annotated[dict[str, Value] | None, Depends(optional_user)],
    name: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    timezone: Annotated[str | None, Form()] = None,
) -> Response:
    if not _code_ok(settings, code):
        return _bad_code(request)
    if user is not None:
        return RedirectResponse("/", status_code=303)
    return register(request, db, clock, settings, name, password, timezone, code)
