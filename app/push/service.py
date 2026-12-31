"""Push devices: registration rules, per-kind switches, and delivery."""

import hashlib
import logging
import re
import secrets
from collections.abc import Mapping
from urllib.parse import urlsplit

from app.core.clock import Clock
from app.core.db import Database
from app.push import sender as senders
from app.push.sender import Sender, Subscription

logger = logging.getLogger(__name__)

COOKIE_NAME = "device_key"
MAX_DEVICES = 10
KINDS = ("new_task", "to_review", "reviewed", "comment", "deadline", "nudge", "card")
DEFAULT_TTL = 86400
TEST_TTL = 60
TEST_LIMIT = 5
TEST_WINDOW_SECONDS = 60
GONE = (404, 410)

_HOST_SUFFIXES = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
_HOSTS = ("fcm.googleapis.com",)
_KEY = re.compile(r"[A-Za-z0-9_=-]+")


class InvalidSubscription(ValueError):
    """The endpoint or the keys are not acceptable."""


def device_hash(cookie: str) -> str:
    return hashlib.sha256(cookie.encode()).hexdigest()


def validate_endpoint(endpoint: object) -> str:
    """Only https URLs on the known push services, with no user info and no port."""
    if not isinstance(endpoint, str) or not 0 < len(endpoint) <= 2048:
        raise InvalidSubscription("endpoint")
    if not endpoint.isascii() or any(ch <= " " or ch in "\\\x7f" for ch in endpoint):
        raise InvalidSubscription("endpoint")
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        raise InvalidSubscription("endpoint") from None
    if parts.scheme != "https" or host is None or parts.netloc.lower() != host:
        raise InvalidSubscription("endpoint")
    if "" in host.split("."):
        raise InvalidSubscription("endpoint")
    if host not in _HOSTS and not any(
        host.endswith(s) and len(host) > len(s) for s in _HOST_SUFFIXES
    ):
        raise InvalidSubscription("endpoint")
    # Only the host is case-insensitive; the rest of the URL is kept as it came.
    return f"https://{host}{endpoint[len('https://') + len(parts.netloc) :]}"


def validate_key(value: object, limit: int) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= limit or not _KEY.fullmatch(value):
        raise InvalidSubscription("keys")
    return value


def new_cookie() -> str:
    return secrets.token_urlsafe(32)


def own_device(db: Database, user_id: int, cookie: str | None) -> dict | None:
    if not cookie:
        return None
    rows = db.execute(
        "SELECT * FROM push_devices WHERE device_key = ? AND user_id = ?",
        (device_hash(cookie), user_id),
    ).rows
    return rows[0] if rows else None


def prefs(db: Database, user_id: int) -> dict[str, bool]:
    """Every kind with its switch; a kind never saved is on."""
    rows = db.execute("SELECT kind, enabled FROM push_prefs WHERE user_id = ?", (user_id,)).rows
    saved = {str(r["kind"]): bool(r["enabled"]) for r in rows}
    return {kind: saved.get(kind, True) for kind in KINDS}


def register(
    db: Database,
    clock: Clock,
    user_id: int,
    cookie: str | None,
    endpoint: str,
    p256dh: str,
    auth: str,
) -> str:
    """Register this device's subscription and return the cookie value to set.

    The same endpoint registered by someone else becomes this user's. Past MAX_DEVICES the
    oldest registrations of the user are removed.
    """
    mine = own_device(db, user_id, cookie)
    if mine is not None:
        assert cookie is not None
        db.batch(
            [
                ("DELETE FROM push_devices WHERE endpoint = ? AND id <> ?", (endpoint, mine["id"])),
                (
                    "UPDATE push_devices SET endpoint = ?, p256dh = ?, auth = ? WHERE id = ?",
                    (endpoint, p256dh, auth, mine["id"]),
                ),
            ]
        )
        return cookie
    fresh = new_cookie()
    db.batch(
        [
            ("DELETE FROM push_devices WHERE endpoint = ?", (endpoint,)),
            (
                "INSERT INTO push_devices (user_id, device_key, endpoint, p256dh, auth, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, device_hash(fresh), endpoint, p256dh, auth, clock.now().isoformat()),
            ),
            (
                "DELETE FROM push_devices WHERE user_id = ? AND id NOT IN ("
                "SELECT id FROM push_devices WHERE user_id = ? ORDER BY created_at DESC, id DESC"
                " LIMIT ?)",
                (user_id, user_id, MAX_DEVICES),
            ),
        ]
    )
    return fresh


def unregister_this_device(db: Database, user_id: int, cookie: str | None) -> None:
    """Delete the registration of the cookie's device, only when it is the user's own."""
    if cookie:
        db.execute(
            "DELETE FROM push_devices WHERE device_key = ? AND user_id = ?",
            (device_hash(cookie), user_id),
        )


def set_pref(db: Database, user_id: int, kind: str, enabled: bool) -> None:
    if kind not in KINDS:
        raise InvalidSubscription("kind")
    db.execute(
        "INSERT INTO push_prefs (user_id, kind, enabled) VALUES (?, ?, ?)"
        " ON CONFLICT (user_id, kind) DO UPDATE SET enabled = excluded.enabled",
        (user_id, kind, int(enabled)),
    )


def take_test_slot(db: Database, clock: Clock, user_id: int) -> bool:
    """Count one test notification; False when the user is past TEST_LIMIT in the window."""
    now = clock.now()
    since = now.timestamp() - TEST_WINDOW_SECONDS
    stamp = f"{now.timestamp():.6f}"
    old = f"{since:.6f}"
    results = db.batch(
        [
            ("DELETE FROM push_test_log WHERE created_at <= ?", (f"{since - 3600:.6f}",)),
            (
                "INSERT INTO push_test_log (user_id, created_at) SELECT ?, ? WHERE ("
                "SELECT COUNT(*) FROM push_test_log WHERE user_id = ? AND created_at > ?) < ?"
                " RETURNING id",
                (user_id, stamp, user_id, old, TEST_LIMIT),
            ),
        ]
    )
    return bool(results[1].rows)


def deliver(
    db: Database,
    sender: Sender,
    devices: list[dict],
    payload: str | Mapping[int, str],
    ttl: int = DEFAULT_TTL,
) -> None:
    """Push to the devices at once, one text or a text for each device id.

    Never raises: a failed push must not fail the caller.

    A registration the push service reports as gone (404/410) is deleted; other failures are
    only logged, with the host and the status, never the endpoint or the keys.
    """
    try:
        targets = [
            (int(d["id"]), Subscription(d["endpoint"], d["p256dh"], d["auth"])) for d in devices
        ]
        results = senders.send_all(sender, targets, payload, ttl=ttl)
        for device_id, status in results.items():
            if status in GONE:
                db.execute("DELETE FROM push_devices WHERE id = ?", (device_id,))
            elif status is not None and not 200 <= status < 300:
                host = next(
                    (senders.host_of(s.endpoint) for i, s in targets if i == device_id), "?"
                )
                logger.warning("Push to %s answered %s", host, status)
    except Exception as exc:
        logger.warning("Push delivery failed: %s", type(exc).__name__)
