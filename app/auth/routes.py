import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response

from app.auth import service
from app.auth.session import clear_session_cookie, optional_user, safe_next, set_session_cookie
from app.core.clock import Clock
from app.core.config import Settings
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db, get_settings
from app.core.templating import render
from app.push import service as push_service

logger = logging.getLogger(__name__)

router = APIRouter()


def _form(request: Request, next_path: str, name: str = "", error: str | None = None, status=200):
    context = {"next": next_path, "name": name, "error": error}
    return render(request, "auth/login.html", context, status_code=status)


@router.get("/login")
def login_form(
    request: Request,
    user: Annotated[dict[str, Value] | None, Depends(optional_user)],
    next: str | None = None,
) -> Response:
    if user is not None:
        return RedirectResponse("/", status_code=303)
    return _form(request, safe_next(next))


@router.post("/login")
def login(
    request: Request,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
    user: Annotated[dict[str, Value] | None, Depends(optional_user)],
    name: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    next: Annotated[str | None, Form()] = None,
) -> Response:
    target = safe_next(next)
    if user is not None:
        return RedirectResponse("/", status_code=303)
    found, locked = service.authenticate(db, clock, name, password)
    if found is None:
        if locked:
            return _form(request, target, name, "auth.login.locked", 429)
        return _form(request, target, name, "auth.login.failed", 400)
    response = RedirectResponse(target, status_code=303)
    set_session_cookie(response, request, settings, clock, found)
    return response


@router.post("/logout")
def logout(
    request: Request,
    db: Annotated[Database, Depends(get_db)],
    user: Annotated[dict[str, Value] | None, Depends(optional_user)],
) -> Response:
    cookie = request.cookies.get(push_service.COOKIE_NAME)
    if user is not None:
        # A failure here must not keep the user signed in.
        try:
            push_service.unregister_this_device(db, int(user["id"]), cookie)  # type: ignore[arg-type]
        except Exception:
            logger.warning("Could not delete the push registration on logout")
    response = RedirectResponse("/login", status_code=303)
    clear_session_cookie(response)
    response.delete_cookie(push_service.COOKIE_NAME, path="/")
    return response
