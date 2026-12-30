from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth.service import InvalidPassword
from app.auth.session import current_user, set_session_cookie
from app.core.clock import Clock
from app.core.config import Settings
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db, get_settings
from app.core.i18n import LANGS
from app.core.templating import render
from app.me import service, timezones

router = APIRouter()

SAVED = ("lang", "timezone", "password")

User = Annotated[dict[str, Value], Depends(current_user)]


LANG_NAMES = {"ko": "한국어", "zh": "中文", "en": "English"}


def _page(
    request: Request,
    user: dict[str, Value],
    clock: Clock,
    error: str | None = None,
    saved: str | None = None,
    status: int = 200,
) -> HTMLResponse:
    context = {
        "nav": "me",
        "user": user,
        "langs": [(code, LANG_NAMES.get(code, code)) for code in LANGS],
        "tz_groups": timezones.timezone_groups(clock, str(user["timezone"])),
        "error": error,
        "saved": saved,
    }
    return render(request, "me/index.html", context, status_code=status)


@router.get("/me")
def me(
    request: Request,
    user: User,
    clock: Annotated[Clock, Depends(get_clock)],
    saved: str | None = None,
) -> HTMLResponse:
    return _page(request, user, clock, saved=saved if saved in SAVED else None)


@router.post("/me/lang")
def change_lang(
    request: Request,
    user: User,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    lang: Annotated[str, Form()] = "",
) -> Response:
    try:
        service.set_language(db, int(user["id"]), lang)  # type: ignore[arg-type]
    except service.InvalidLanguage:
        return _page(request, user, clock, "me.lang.invalid", status=400)
    return RedirectResponse("/me?saved=lang", status_code=303)


@router.post("/me/timezone")
def change_timezone(
    request: Request,
    user: User,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    timezone: Annotated[str, Form()] = "",
) -> Response:
    try:
        service.set_timezone(db, int(user["id"]), timezone)  # type: ignore[arg-type]
    except service.InvalidTimezone:
        return _page(request, user, clock, "me.timezone.invalid", status=400)
    return RedirectResponse("/me?saved=timezone", status_code=303)


@router.post("/me/password")
def change_password(
    request: Request,
    user: User,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_password: Annotated[str, Form()] = "",
    new_password: Annotated[str, Form()] = "",
) -> Response:
    try:
        updated = service.change_password(db, clock, user, current_password, new_password)
    except service.WrongPassword:
        return _page(request, user, clock, "me.password.wrong", status=400)
    except InvalidPassword:
        return _page(request, user, clock, "auth.join.invalid_password", status=400)
    response = RedirectResponse("/me?saved=password", status_code=303)
    set_session_cookie(response, request, settings, clock, updated)
    return response
