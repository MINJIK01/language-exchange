"""Signed-cookie sessions and the current-user dependencies."""

import base64
import binascii
import hashlib
import hmac
import json
from datetime import datetime, timedelta
from typing import Annotated
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request, Response

from app.auth.service import get_user
from app.core.clock import Clock
from app.core.config import Settings
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db, get_settings

COOKIE_NAME = "session"
SESSION_LIFETIME = timedelta(days=90)
REISSUE_AFTER = timedelta(days=1)


def _sign(secret: str, payload: bytes) -> str:
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


def make_cookie_value(settings: Settings, clock: Clock, user: dict[str, Value]) -> str:
    """Sign the user id, the issue time and the user's password-change marker."""
    data = {
        "uid": user["id"],
        "iat": clock.now().isoformat(),
        "pwd": user["password_changed_at"],
    }
    payload = base64.urlsafe_b64encode(json.dumps(data).encode())
    return f"{payload.decode()}.{_sign(settings.session_secret, payload)}"


def _parse_cookie(settings: Settings, value: str) -> tuple[int, datetime, str] | None:
    try:
        payload_text, signature = value.rsplit(".", 1)
        payload = payload_text.encode("ascii")
        if not hmac.compare_digest(signature, _sign(settings.session_secret, payload)):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload))
        uid, pwd = data["uid"], data["pwd"]
        issued = datetime.fromisoformat(data["iat"])
        if not isinstance(uid, int) or not isinstance(pwd, str) or issued.tzinfo is None:
            return None
        return uid, issued, pwd
    except (ValueError, KeyError, TypeError, binascii.Error):
        return None


def set_session_cookie(
    response: Response, request: Request, settings: Settings, clock: Clock, user: dict[str, Value]
) -> None:
    _set_cookie(response, request, make_cookie_value(settings, clock, user))


def _set_cookie(response: Response, request: Request, value: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        value,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def safe_next(value: str | None) -> str:
    """Return value only if it is an app-internal path; otherwise '/'."""
    if not value or not value.startswith("/") or value.startswith(("//", "/\\")):
        return "/"
    if any(ch in value for ch in "\\\r\n\t") or any(ord(ch) < 32 for ch in value):
        return "/"
    return value


def optional_user(
    request: Request,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Value] | None:
    """The logged-in user, or None. Never raises for a bad cookie."""
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        return None
    parsed = _parse_cookie(settings, raw)
    if parsed is None:
        return None
    uid, issued, pwd = parsed
    now = clock.now()
    if now - issued >= SESSION_LIFETIME:
        return None
    user = get_user(db, uid)
    if user is None or user["password_changed_at"] != pwd:
        return None
    request.state.lang = user["lang"]
    if now - issued > REISSUE_AFTER:
        # Applied to the final response by refresh_session_middleware.
        request.state.session_refresh = make_cookie_value(settings, clock, user)
    return user


def current_user(
    request: Request, user: Annotated[dict[str, Value] | None, Depends(optional_user)]
) -> dict[str, Value]:
    if user is None:
        target = request.url.path
        if request.url.query:
            target += "?" + request.url.query
        raise HTTPException(303, headers={"Location": f"/login?next={quote(target, safe='')}"})
    return user


async def refresh_session_middleware(request: Request, call_next):
    """Attach the reissued session cookie, if a dependency asked for one, to any response."""
    response = await call_next(request)
    value = getattr(request.state, "session_refresh", None)
    # A route that set or cleared the session cookie itself wins over the refresh.
    route_set_cookie = any(
        header.startswith(f"{COOKIE_NAME}=") for header in response.headers.getlist("set-cookie")
    )
    if value is not None and not route_set_cookie:
        _set_cookie(response, request, value)
    return response
