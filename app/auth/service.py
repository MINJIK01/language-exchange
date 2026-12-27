"""Users: name rules, password hashing and account creation."""

import unicodedata

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.clock import Clock
from app.core.db import Database, DatabaseError, Value

NAME_MAX_LENGTH = 20
PASSWORD_MIN_LENGTH = 8

_hasher = PasswordHasher()


class InvalidName(ValueError):
    """The name is empty or longer than NAME_MAX_LENGTH."""


class InvalidPassword(ValueError):
    """The password is shorter than PASSWORD_MIN_LENGTH."""


class DuplicateName(Exception):
    """Another user already has this name."""


def normalize_name(raw: str) -> str:
    """NFC-normalize and strip the name; raise InvalidName unless it is 1-20 characters."""
    name = unicodedata.normalize("NFC", raw).strip()
    if not 1 <= len(name) <= NAME_MAX_LENGTH:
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
) -> dict[str, Value]:
    """Create a user. The invite code is checked by the caller, not here."""
    clean = normalize_name(name)
    validate_password(password)
    key = name_key(clean)
    if get_user_by_name(db, clean) is not None:
        raise DuplicateName(clean)
    now = clock.now().isoformat()
    try:
        result = db.execute(
            "INSERT INTO users (name, name_key, password_hash, lang, timezone, created_at,"
            " password_changed_at) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING *",
            (clean, key, hash_password(password), lang, timezone, now, now),
        )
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
    return unicodedata.normalize("NFC", raw).strip()


def get_user(db: Database, user_id: int) -> dict[str, Value] | None:
    rows = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).rows
    return rows[0] if rows else None
