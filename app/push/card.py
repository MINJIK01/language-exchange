from fastapi import Request

from app.core.config import Settings
from app.core.db import Database
from app.push import service
from app.push.keys import public_key


def push_card(
    request: Request, settings: Settings, db: Database, user_id: int
) -> dict[str, object] | None:
    """The public key and whether this device is registered; None (no card) without a usable key."""
    key = public_key(settings)
    if key is None:
        return None
    cookie = request.cookies.get(service.COOKIE_NAME)
    return {"key": key, "registered": service.own_device(db, user_id, cookie) is not None}
