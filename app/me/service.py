"""Account settings: display (language and time zone) and password changes."""

import secrets
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.auth.service import hash_password, validate_password, verify_password
from app.core.clock import Clock
from app.core.db import Database, Value
from app.core.i18n import LANGS


class InvalidLanguage(ValueError):
    """The language is not one of LANGS."""


class InvalidTimezone(ValueError):
    """The name is not a known IANA zone."""


class WrongPassword(Exception):
    """The current password does not match."""


def set_display(db: Database, user_id: int, lang: str, raw_timezone: str) -> None:
    """Save language and time zone together; neither is saved if either is invalid."""
    if lang not in LANGS:
        raise InvalidLanguage(lang)
    name = raw_timezone.strip()
    try:
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError, OSError):
        raise InvalidTimezone(raw_timezone) from None
    db.execute("UPDATE users SET lang = ?, timezone = ? WHERE id = ?", (lang, name, user_id))


def change_password(
    db: Database,
    clock: Clock,
    user: dict[str, Value],
    current: str,
    new: str,
    keep_device_key: str | None = None,
) -> dict[str, Value]:
    """Change the password and return the updated user.

    password_changed_at is signed into every session cookie, so changing it signs out
    other devices. The random suffix keeps it different even within the same instant.
    The push registrations but the one with keep_device_key go in the same batch.
    """
    if not verify_password(str(user["password_hash"]), current):
        raise WrongPassword()
    validate_password(new)
    marker = f"{clock.now().isoformat()}#{secrets.token_hex(4)}"
    results = db.batch(
        [
            (
                "UPDATE users SET password_hash = ?, password_changed_at = ? WHERE id = ?"
                " RETURNING *",
                (hash_password(new), marker, user["id"]),
            ),
            (
                "DELETE FROM push_devices WHERE user_id = ? AND device_key <> ?",
                (user["id"], keep_device_key or ""),
            ),
        ]
    )
    return results[0].rows[0]
