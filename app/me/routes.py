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
from app.push import service as push_service
from app.push.card import push_card

router = APIRouter()

SAVED = ("settings", "password")

User = Annotated[dict[str, Value], Depends(current_user)]


LANG_NAMES = {"ko": "한국어", "zh": "中文", "en": "English"}


def _page(
    request: Request,
    user: dict[str, Value],
    clock: Clock,
    settings: Settings,
    db: Database,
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
        "push": _push(request, settings, db, int(user["id"])),  # type: ignore[arg-type]
    }
    return render(request, "me/index.html", context, status_code=status)


def _push(
    request: Request, settings: Settings, db: Database, user_id: int
) -> dict[str, object] | None:
    card = push_card(request, settings, db, user_id)
    if card is None:
        return None
    prefs = push_service.prefs(db, user_id)
    # The card switch is for people in a subject that uses cards.
    uses_cards = db.execute(
        "SELECT 1 FROM subject_members m JOIN subjects s ON s.id = m.subject_id"
        " WHERE m.user_id = ? AND m.left_at IS NULL AND s.cards_enabled = 1"
        " AND s.archived_at IS NULL LIMIT 1",
        (user_id,),
    ).rows
    if not uses_cards:
        del prefs["card"]
    return {**card, "prefs": prefs}


def _password_error(request: Request, user: dict[str, Value], error: str) -> HTMLResponse:
    context = {"nav": "me", "user": user, "error": error}
    return render(request, "me/password.html", context, status_code=400)


@router.get("/me")
def me(
    request: Request,
    user: User,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
    saved: str | None = None,
) -> HTMLResponse:
    return _page(request, user, clock, settings, db, saved=saved if saved in SAVED else None)


@router.post("/me/settings")
def change_settings(
    request: Request,
    user: User,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
    lang: Annotated[str, Form()] = "",
    timezone: Annotated[str, Form()] = "",
) -> Response:
    try:
        service.set_display(db, int(user["id"]), lang, timezone)  # type: ignore[arg-type]
    except service.InvalidLanguage:
        return _page(request, user, clock, settings, db, "me.lang.invalid", status=400)
    except service.InvalidTimezone:
        return _page(request, user, clock, settings, db, "me.timezone.invalid", status=400)
    return RedirectResponse("/me?saved=settings", status_code=303)


@router.get("/me/password")
def password_page(request: Request, user: User) -> HTMLResponse:
    return render(request, "me/password.html", {"nav": "me", "user": user, "error": None})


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
    cookie = request.cookies.get(push_service.COOKIE_NAME)
    try:
        updated = service.change_password(
            db,
            clock,
            user,
            current_password,
            new_password,
            push_service.device_hash(cookie) if cookie else None,
        )
    except service.WrongPassword:
        return _password_error(request, user, "me.password.wrong")
    except InvalidPassword:
        return _password_error(request, user, "auth.join.invalid_password")
    response = RedirectResponse("/me?saved=password", status_code=303)
    set_session_cookie(response, request, settings, clock, updated)
    return response
