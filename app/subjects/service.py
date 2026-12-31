"""Subjects: creating, renaming and archiving them."""

from typing import TYPE_CHECKING

from app.auth.service import normalize_name
from app.cards.reading import make_reading
from app.core.clock import Clock
from app.core.db import Database, Value

if TYPE_CHECKING:
    from app.goals.service import GoalInput

SUBJECT_NAME_MAX_LENGTH = 40
KINDS = ("learn", "solo", "together")
ROLES = ("learner", "helper")
CARD_READINGS = ("pinyin", "romaja")
# Emoji variation selectors and the zero width joiner, found inside common emoji.
_EMOJI_PARTS = frozenset("\ufe0e\ufe0f\u200d")


class InvalidKind(ValueError):
    """The kind is not one of KINDS."""


class InvalidRole(ValueError):
    """The role is not one of ROLES."""


class InvalidReading(ValueError):
    """The reading is not one of CARD_READINGS."""


class SubjectNotFound(Exception):
    """No such subject."""


class SubjectArchived(Exception):
    """The subject is archived and cannot be changed."""


def normalize_subject_name(raw: str) -> str:
    """Like user names, up to 40 characters, but emoji parts are allowed; raise InvalidName."""
    return normalize_name(raw, SUBJECT_NAME_MAX_LENGTH, _EMOJI_PARTS)


def creator_role(kind: str, chosen_role: str | None) -> str:
    """The stored role of the creator: the chosen one for 'learn', else learner."""
    if kind not in KINDS:
        raise InvalidKind(kind)
    if kind == "learn":
        if chosen_role not in ROLES:
            raise InvalidRole(chosen_role)
        return chosen_role
    return "learner"


def create_subject(
    db: Database,
    clock: Clock,
    user_id: int,
    name: str,
    kind: str,
    role: str | None = None,
    goal: "GoalInput | None" = None,
    cards_enabled: bool = False,
) -> dict[str, Value]:
    """Create a subject, its creator's member row and optionally a goal; return the subject."""
    stored_role = creator_role(kind, role)
    clean = normalize_subject_name(name)
    now = clock.now().isoformat()
    statements = [
        (
            "INSERT INTO subjects (created_by, name, kind, created_at, cards_enabled)"
            " VALUES (?, ?, ?, ?, ?) RETURNING *",
            (user_id, clean, kind, now, int(cards_enabled)),
        ),
        (
            "INSERT INTO subject_members (subject_id, user_id, role, joined_at)"
            " VALUES (last_insert_rowid(), ?, ?, ?)",
            (user_id, stored_role, now),
        ),
    ]
    if goal is not None:
        from app.goals.service import insert_statement

        statements.append(insert_statement(clock, user_id, goal))
    results = db.batch(statements)
    return results[0].rows[0]


def get_subject(db: Database, subject_id: int) -> dict[str, Value] | None:
    rows = db.execute("SELECT * FROM subjects WHERE id = ?", (subject_id,)).rows
    return rows[0] if rows else None


def rename_subject(db: Database, subject_id: int, name: str) -> dict[str, Value]:
    """Rename an active subject; raise SubjectArchived if it is archived."""
    clean = normalize_subject_name(name)
    rows = db.execute(
        "UPDATE subjects SET name = ? WHERE id = ? AND archived_at IS NULL RETURNING *",
        (clean, subject_id),
    ).rows
    if rows:
        return rows[0]
    if get_subject(db, subject_id) is None:
        raise SubjectNotFound(subject_id)
    raise SubjectArchived(subject_id)


def archive_subject(db: Database, clock: Clock, subject_id: int) -> None:
    """Archive a subject; archiving twice keeps the first time."""
    rows = db.execute(
        "UPDATE subjects SET archived_at = COALESCE(archived_at, ?) WHERE id = ? RETURNING id",
        (clock.now().isoformat(), subject_id),
    ).rows
    if not rows:
        raise SubjectNotFound(subject_id)


def unarchive_subject(db: Database, clock: Clock, subject_id: int) -> None:
    """Unarchive a subject and note when, so repeats skip the days it was archived."""
    rows = db.execute(
        "UPDATE subjects SET archived_at = NULL, unarchived_at = ? WHERE id = ? RETURNING id",
        (clock.now().isoformat(), subject_id),
    ).rows
    if not rows:
        raise SubjectNotFound(subject_id)


def _remake_readings(db: Database, subject_id: int, reading: str) -> None:
    """Make the readings again for cards nobody edited; with no setting nothing is touched."""
    cards = db.execute(
        "SELECT id, front, reading FROM cards WHERE subject_id = ? AND reading_edited = 0",
        (subject_id,),
    ).rows
    statements = []
    for c in cards:
        new = make_reading(reading, str(c["front"]))
        if new != c["reading"]:
            statements.append(
                (
                    "UPDATE cards SET reading = ? WHERE id = ?"
                    " AND reading_edited = 0 AND front = ?",
                    (new, c["id"], c["front"]),
                )
            )
    if statements:
        db.batch(statements)


def set_cards(
    db: Database, subject_id: int, enabled: bool, reading: str | None
) -> dict[str, Value]:
    """Turn cards on or off and pick the reading; existing cards stay either way."""
    if reading is not None and reading not in CARD_READINGS:
        raise InvalidReading(reading)
    rows = db.execute(
        "UPDATE subjects SET cards_enabled = ?, card_reading = ?"
        " WHERE id = ? AND archived_at IS NULL RETURNING *",
        (int(enabled), reading, subject_id),
    ).rows
    if rows:
        if reading is not None:
            _remake_readings(db, subject_id, reading)
        return rows[0]
    if get_subject(db, subject_id) is None:
        raise SubjectNotFound(subject_id)
    raise SubjectArchived(subject_id)
