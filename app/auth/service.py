"""Users: name rules, password hashing and account creation."""

import re
import unicodedata
from collections.abc import Sequence
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.clock import Clock
from app.core.db import Database, DatabaseError, Statement, Value

NAME_MAX_LENGTH = 20
PASSWORD_MIN_LENGTH = 8

_hasher = PasswordHasher()
_SPACES = re.compile(" {2,}")
# Printable per str.isprintable() but rendered invisible.
_INVISIBLE = frozenset(
    ["\u034f", "\u115f", "\u1160", "\u2800", "\u3164", "\uffa0"]
    + [chr(c) for c in range(0xFE00, 0xFE10)]
)


class InvalidName(ValueError):
    """The name is empty or longer than NAME_MAX_LENGTH."""


class InvalidPassword(ValueError):
    """The password is shorter than PASSWORD_MIN_LENGTH."""


class DuplicateName(Exception):
    """Another user already has this name."""


def normalize_name(
    raw: str, max_length: int = NAME_MAX_LENGTH, allowed: frozenset[str] = frozenset()
) -> str:
    """Normalize a name; raise InvalidName unless it is 1-max_length visible characters.

    Characters in `allowed` may appear inside a name but do not count as visible.
    """
    name = normalize_name_lenient(raw)
    if not 1 <= len(name) <= max_length:
        raise InvalidName(raw)
    visible = "".join(ch for ch in name if ch not in allowed)
    if not visible.strip() or not visible.isprintable():
        raise InvalidName(raw)
    if any(ch in _INVISIBLE for ch in visible):
        raise InvalidName(raw)
    return name


def name_key(name: str) -> str:
    """The comparison key: names equal after NFC and case folding are the same name."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def validate_password(password: str) -> None:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise InvalidPassword()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_user(
    db: Database,
    clock: Clock,
    name: str,
    password: str,
    *,
    lang: str = "ko",
    timezone: str = "Asia/Seoul",
    extra: Sequence[Statement] = (),
) -> dict[str, Value]:
    """Create a user. The invite code is checked by the caller, not here.

    `extra` statements run in the same batch right after the insert, where
    last_insert_rowid() is the new user's id; if any fails, no user is created.
    """
    clean = normalize_name(name)
    validate_password(password)
    key = name_key(clean)
    if get_user_by_name(db, clean) is not None:
        raise DuplicateName(clean)
    now = clock.now().isoformat()
    try:
        insert: Statement = (
            "INSERT INTO users (name, name_key, password_hash, lang, timezone, created_at,"
            " password_changed_at) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING *",
            (clean, key, hash_password(password), lang, timezone, now, now),
        )
        result = db.batch([insert, *extra])[0] if extra else db.execute(*insert)
    except DatabaseError as exc:
        # A concurrent signup may have won the UNIQUE(name_key) race.
        if get_user_by_name(db, clean) is not None:
            raise DuplicateName(clean) from exc
        raise
    return result.rows[0]


def get_user_by_name(db: Database, name: str) -> dict[str, Value] | None:
    key = name_key(normalize_name_lenient(name))
    rows = db.execute("SELECT * FROM users WHERE name_key = ?", (key,)).rows
    return rows[0] if rows else None


def normalize_name_lenient(raw: str) -> str:
    """NFC, strip, and collapse runs of U+0020; shared by signup and login."""
    return _SPACES.sub(" ", unicodedata.normalize("NFC", raw).strip())


def get_user(db: Database, user_id: int) -> dict[str, Value] | None:
    rows = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).rows
    return rows[0] if rows else None


MAX_FAILED_LOGINS = 5
LOCK_DURATION = timedelta(minutes=15)
_KEY_MAX_LENGTH = 100

_dummy_hash: str | None = None


def _dummy_password_hash() -> str:
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("dummy-password-for-timing")
    return _dummy_hash


def _attempt_key(name: str) -> str:
    return name_key(normalize_name_lenient(name))[:_KEY_MAX_LENGTH]


def is_locked(db: Database, clock: Clock, name: str) -> bool:
    return _key_locked(db, clock, _attempt_key(name))


def _key_locked(db: Database, clock: Clock, key: str) -> bool:
    rows = db.execute("SELECT locked_until FROM login_attempts WHERE name_key = ?", (key,)).rows
    locked_until = rows[0]["locked_until"] if rows else None
    return isinstance(locked_until, str) and locked_until > clock.now().isoformat()


def _count_attempt(db: Database, clock: Clock, key: str) -> int:
    """Count this attempt in one statement, before the password is checked."""
    now = clock.now().isoformat()
    lock_until = (clock.now() + LOCK_DURATION).isoformat()
    row = db.execute(
        "INSERT INTO login_attempts (name_key, failed_count, locked_until) VALUES (?, 1, NULL)"
        " ON CONFLICT(name_key) DO UPDATE SET"
        " failed_count = CASE WHEN locked_until IS NOT NULL AND locked_until <= ?"
        " THEN 1 ELSE failed_count + 1 END,"
        " locked_until = CASE"
        " WHEN locked_until IS NOT NULL AND locked_until > ? THEN locked_until"
        " WHEN (CASE WHEN locked_until IS NOT NULL AND locked_until <= ?"
        " THEN 1 ELSE failed_count + 1 END) >= ? THEN ?"
        " ELSE NULL END"
        " RETURNING failed_count, locked_until",
        (key, now, now, now, MAX_FAILED_LOGINS, lock_until),
    ).rows[0]
    count = row["failed_count"]
    return count if isinstance(count, int) else MAX_FAILED_LOGINS + 1


def authenticate(
    db: Database, clock: Clock, name: str, password: str
) -> tuple[dict[str, Value] | None, bool]:
    """Check a login. Returns (user, locked); user is None on failure or while locked."""
    stripped = normalize_name_lenient(name)
    key = name_key(stripped)[:_KEY_MAX_LENGTH]
    count = _count_attempt(db, clock, key)
    if count > MAX_FAILED_LOGINS:
        return None, True
    user = None
    if len(stripped) <= NAME_MAX_LENGTH:
        rows = db.execute("SELECT * FROM users WHERE name_key = ?", (key,)).rows
        user = rows[0] if rows else None
    if user is None:
        verify_password(_dummy_password_hash(), password)
        ok = False
    else:
        ok = verify_password(str(user["password_hash"]), password)
    if ok:
        db.execute("DELETE FROM login_attempts WHERE name_key = ?", (key,))
        return user, False
    if count >= MAX_FAILED_LOGINS:
        return None, True
    return None, False


DEFAULT_TIMEZONE = "Asia/Seoul"


def valid_timezone(raw: str | None) -> str:
    """Return raw if it is a known IANA zone name, else DEFAULT_TIMEZONE."""
    name = (raw or "").strip()
    if not name:
        return DEFAULT_TIMEZONE
    try:
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError, OSError):
        return DEFAULT_TIMEZONE
    return name
