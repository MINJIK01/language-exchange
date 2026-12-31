import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.auth.session import current_user
from app.core.clock import Clock
from app.core.config import Settings
from app.core.db import Database, DatabaseError, Value
from app.core.deps import get_clock, get_db, get_settings
from app.push import service

logger = logging.getLogger(__name__)

COOKIE_MAX_AGE = 400 * 24 * 3600


def _enabled(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """Without the VAPID key nothing can be sent, so the API does not exist."""
    if not settings.vapid_private_key:
        raise HTTPException(404)


router = APIRouter(prefix="/push", dependencies=[Depends(_enabled)])

User = Annotated[dict[str, Value], Depends(current_user)]
Db = Annotated[Database, Depends(get_db)]


def _error(code: str, status: int) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


async def _json(request: Request) -> dict | None:
    try:
        body = json.loads(await request.body())
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


@router.post("/devices")
async def register_device(
    request: Request, user: User, db: Db, clock: Annotated[Clock, Depends(get_clock)]
) -> Response:
    body = await _json(request)
    keys = body.get("keys") if body else None
    if body is None or not isinstance(keys, dict):
        return _error("invalid", 400)
    try:
        endpoint = service.validate_endpoint(body.get("endpoint"))
        p256dh = service.validate_key(keys.get("p256dh"), 200)
        auth = service.validate_key(keys.get("auth"), 100)
    except service.InvalidSubscription:
        return _error("invalid", 400)
    cookie = service.register(
        db,
        clock,
        int(user["id"]),  # type: ignore[arg-type]
        request.cookies.get(service.COOKIE_NAME),
        endpoint,
        p256dh,
        auth,
    )
    response = JSONResponse({"ok": True})
    response.set_cookie(
        service.COOKIE_NAME,
        cookie,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )
    return response


@router.delete("/devices")
def unregister_device(request: Request, user: User, db: Db) -> Response:
    service.unregister_this_device(
        db,
        int(user["id"]),  # type: ignore[arg-type]
        request.cookies.get(service.COOKIE_NAME),
    )
    response = JSONResponse({"ok": True})
    response.delete_cookie(service.COOKIE_NAME, path="/")
    return response


@router.put("/prefs")
async def save_pref(request: Request, user: User, db: Db) -> Response:
    body = await _json(request)
    if body is None or not isinstance(body.get("enabled"), bool):
        return _error("invalid", 400)
    try:
        service.set_pref(db, int(user["id"]), str(body.get("kind")), body["enabled"])  # type: ignore[arg-type]
    except service.InvalidSubscription:
        return _error("invalid", 400)
    except DatabaseError:
        logger.warning("Could not save a push preference")
        return _error("save_failed", 500)
    return JSONResponse({"ok": True})


@router.post("/test")
def send_test(
    request: Request, user: User, db: Db, clock: Annotated[Clock, Depends(get_clock)]
) -> Response:
    user_id = int(user["id"])  # type: ignore[arg-type]
    device = service.own_device(db, user_id, request.cookies.get(service.COOKIE_NAME))
    if device is None:
        raise HTTPException(404)
    if not service.take_test_slot(db, clock, user_id):
        return _error("too_many", 429)
    translator = request.app.state.translator
    lang = str(user["lang"])
    payload = json.dumps(
        {
            "kind": "test",
            "title": translator.t(lang, "push.test.title"),
            "body": translator.t(lang, "push.test.body"),
            "url": "/me",
        },
        ensure_ascii=False,
    )
    sender = request.app.state.push_sender
    service.deliver(db, sender, [device], payload)
    return JSONResponse({"ok": True})
