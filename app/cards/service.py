"""Study cards: validation, adding, filling, permissions and the card lists."""

import unicodedata
from dataclasses import dataclass

from app.auth.service import InvalidName, normalize_name
from app.cards.reading import make_reading
from app.core.clock import Clock
from app.core.db import Database, DatabaseError, Value
from app.subjects.service import _EMOJI_PARTS

FRONT_MAX_LENGTH = 200
BACK_MAX_LENGTH = 1000
EXAMPLE_MAX_LENGTH = 1000
MEMO_MAX_LENGTH = 1000
READING_MAX_LENGTH = 200
PAGE_SIZE = 50

Card = dict[str, Value]


class InvalidCard(ValueError):
    """A field is empty (front) or too long; `field` names it."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


class NotAllowed(Exception):
    """The user may not do this to the card."""


class CardNotFound(Exception):
    """No such card in the subject."""


@dataclass(frozen=True)
class AddResult:
    card_id: int
    created: bool


def _clean(raw: str, field: str, max_length: int, required: bool = False) -> str:
    text = unicodedata.normalize("NFC", raw).strip()
    if len(text) > max_length or (required and not text):
        raise InvalidCard(field)
    return text


def validate_front(raw: str) -> str:
    """One visible line, the same rules as a task title."""
    try:
        return normalize_name(raw, FRONT_MAX_LENGTH, _EMOJI_PARTS)
    except InvalidName:
        raise InvalidCard("front") from None


def validate_back(raw: str) -> str:
    return _clean(raw, "back", BACK_MAX_LENGTH)


def validate_example(raw: str) -> str:
    return _clean(raw, "example", EXAMPLE_MAX_LENGTH)


def validate_reading(raw: str) -> str:
    return _clean(raw, "reading", READING_MAX_LENGTH)


def validate_memo(raw: str) -> str:
    return _clean(raw, "memo", MEMO_MAX_LENGTH)


# Permissions. kind is the subject's kind, role the member's stored role.
# 'together' has no teacher or supervisor: only the creator and the filler edit.
#
#   what                      who
#   add, fill an empty back   every participant (checked by the caller)
#   edit front, reading       the card's creator, teacher and supervisor
#   edit back, example, memo  the card's filler, teacher and supervisor
#   delete                    the card's creator, the subject's creator


def _is_overseer(kind: str, role: str) -> bool:
    return kind != "together" and role == "helper"


def can_edit_front(kind: str, role: str, user_id: int, card: Card) -> bool:
    return card["created_by"] == user_id or _is_overseer(kind, role)


def can_edit_back(kind: str, role: str, user_id: int, card: Card) -> bool:
    return card["filled_by"] == user_id or _is_overseer(kind, role)


def can_delete(user_id: int, card: Card, subject_creator_id: int) -> bool:
    return user_id in (card["created_by"], subject_creator_id)


def cards_enabled(db: Database, subject_id: int) -> bool:
    rows = db.execute("SELECT cards_enabled FROM subjects WHERE id = ?", (subject_id,)).rows
    return bool(rows and rows[0]["cards_enabled"])


def subject_reading(db: Database, subject_id: int) -> str | None:
    """The subject's reading setting: 'pinyin', 'romaja' or None."""
    rows = db.execute("SELECT card_reading FROM subjects WHERE id = ?", (subject_id,)).rows
    return str(rows[0]["card_reading"]) if rows and rows[0]["card_reading"] else None


def edit_reading(card: Card, setting: str | None) -> str:
    """The reading the edit form starts with: also an edited one when the setting is off."""
    return str(card["reading"]) if setting or card["reading_edited"] else ""


def card_count(db: Database, subject_id: int) -> int:
    rows = db.execute("SELECT COUNT(*) AS n FROM cards WHERE subject_id = ?", (subject_id,)).rows
    return int(rows[0]["n"])  # type: ignore[arg-type]


def get_card(db: Database, subject_id: int, card_id: int) -> Card | None:
    rows = db.execute(
        "SELECT * FROM cards WHERE id = ? AND subject_id = ?", (card_id, subject_id)
    ).rows
    return rows[0] if rows else None


def add_card(
    db: Database,
    clock: Clock,
    subject_id: int,
    user_id: int,
    front: str,
    back: str = "",
    example: str = "",
    memo: str = "",
    reading: str = "",
) -> AddResult:
    """Add a card; if the subject already has this front, return that card's id instead."""
    values = (
        validate_front(front),
        validate_back(back),
        validate_example(example),
        validate_memo(memo),
        validate_reading(reading),
    )
    now = clock.now().isoformat()
    filled = (user_id, now) if values[1] else (None, None)
    edited = int(bool(values[4]))
    made = values[4] or make_reading(subject_reading(db, subject_id), values[0])
    rows = db.execute(
        "INSERT INTO cards (subject_id, front, back, example, memo, reading, reading_edited,"
        " created_by, created_at, filled_by, filled_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (subject_id, front) DO NOTHING RETURNING id",
        (subject_id, *values[:4], made, edited, user_id, now, *filled),
    ).rows
    if rows:
        return AddResult(int(rows[0]["id"]), True)  # type: ignore[arg-type]
    existing = db.execute(
        "SELECT id FROM cards WHERE subject_id = ? AND front = ?", (subject_id, values[0])
    ).rows
    return AddResult(int(existing[0]["id"]), False)  # type: ignore[arg-type]


def fill_card(
    db: Database,
    clock: Clock,
    subject_id: int,
    card_id: int,
    user_id: int,
    back: str,
    example: str = "",
    memo: str = "",
) -> Card | None:
    """Fill a card whose back is empty. Return the card, or None if someone filled it first."""
    clean_back = _clean(back, "back", BACK_MAX_LENGTH, required=True)
    rows = db.execute(
        "UPDATE cards SET back = ?, example = ?, memo = ?,"
        " filled_by = ?, filled_at = ?"
        " WHERE id = ? AND subject_id = ? AND back = '' RETURNING *",
        (
            clean_back,
            validate_example(example),
            validate_memo(memo),
            user_id,
            clock.now().isoformat(),
            card_id,
            subject_id,
        ),
    ).rows
    if rows:
        return rows[0]
    if get_card(db, subject_id, card_id) is None:
        raise CardNotFound(card_id)
    return None


def edit_card(
    db: Database,
    clock: Clock,
    subject_id: int,
    card_id: int,
    user_id: int,
    kind: str,
    role: str,
    front: str,
    reading: str,
    back: str,
    example: str = "",
    memo: str = "",
) -> AddResult:
    """Change the sides of a card the user may edit; the other side is left alone.

    A front that another card has returns that card's id and changes nothing.
    """
    card = get_card(db, subject_id, card_id)
    if card is None:
        raise CardNotFound(card_id)
    sets: list[str] = []
    params: list[Value] = []
    where = ""
    where_params: list[Value] = []
    clean_front = ""
    if can_edit_front(kind, role, user_id, card):
        clean_front = validate_front(front)
        clean_reading = validate_reading(reading)
        setting = subject_reading(db, subject_id)
        if clean_reading != edit_reading(card, setting):
            new_reading, edited = clean_reading, 1
        elif clean_front != card["front"]:
            new_reading, edited = make_reading(setting, clean_front), 0
        else:
            new_reading, edited = card["reading"], card["reading_edited"]
        sets += ["front = ?", "reading = ?", "reading_edited = ?"]
        params += [clean_front, new_reading, edited]
        where = (
            " AND NOT EXISTS (SELECT 1 FROM cards WHERE subject_id = ? AND front = ? AND id <> ?)"
        )
        where_params = [subject_id, clean_front, card_id]
    if card["back"] != "" and can_edit_back(kind, role, user_id, card):
        # A filled back can be changed but never emptied; an empty one is filled with fill_card.
        clean_back = _clean(back, "back", BACK_MAX_LENGTH, required=True)
        now = clock.now().isoformat()
        sets += [
            "back = ?",
            "example = ?",
            "memo = ?",
            "filled_by = CASE WHEN ? = '' THEN NULL WHEN back = '' THEN ? ELSE filled_by END",
            "filled_at = CASE WHEN ? = '' THEN NULL WHEN back = '' THEN ? ELSE filled_at END",
        ]
        params += [
            clean_back,
            validate_example(example),
            validate_memo(memo),
            clean_back,
            user_id,
            clean_back,
            now,
        ]
    if not sets:
        raise NotAllowed
    try:
        rows = db.execute(
            f"UPDATE cards SET {', '.join(sets)} WHERE id = ? AND subject_id = ?{where}"
            " RETURNING id",
            (*params, card_id, subject_id, *where_params),
        ).rows
    except DatabaseError as e:
        # Someone else took this front between the check and the write.
        if "UNIQUE" not in str(e):
            raise
        rows = []
    if rows:
        return AddResult(card_id, True)
    taken = (
        db.execute(
            "SELECT id FROM cards WHERE subject_id = ? AND front = ? AND id <> ?",
            (subject_id, clean_front, card_id),
        ).rows
        if clean_front
        else []
    )
    if taken:
        return AddResult(int(taken[0]["id"]), False)  # type: ignore[arg-type]
    raise CardNotFound(card_id)


def filled_count(db: Database, subject_id: int) -> int:
    rows = db.execute(
        "SELECT COUNT(*) AS n FROM cards WHERE subject_id = ? AND back <> ''", (subject_id,)
    ).rows
    return int(rows[0]["n"])  # type: ignore[arg-type]


def delete_card(db: Database, subject_id: int, card_id: int) -> None:
    rows = db.execute(
        "DELETE FROM cards WHERE id = ? AND subject_id = ? RETURNING id", (card_id, subject_id)
    ).rows
    if not rows:
        raise CardNotFound(card_id)


@dataclass(frozen=True)
class CardLists:
    to_explain: list[Card]  # empty backs that others asked for
    waiting: list[Card]  # empty backs the viewer asked for
    cards: list[Card]  # filled cards, newest first, one page
    has_more: bool


def list_cards(db: Database, subject_id: int, user_id: int, page: int = 1) -> CardLists:
    """The three card groups in two queries, however many cards there are."""
    empty = db.execute(
        "SELECT * FROM cards WHERE subject_id = ? AND back = '' ORDER BY id", (subject_id,)
    ).rows
    to_explain = [c for c in empty if c["created_by"] != user_id]
    waiting = [c for c in empty if c["created_by"] == user_id]
    page = max(page, 1)
    filled = db.execute(
        "SELECT * FROM cards WHERE subject_id = ? AND back <> '' ORDER BY id DESC LIMIT ? OFFSET ?",
        (subject_id, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE),
    ).rows
    return CardLists(to_explain, waiting, filled[:PAGE_SIZE], len(filled) > PAGE_SIZE)


TODAY_SHOWN = 5


@dataclass(frozen=True)
class TodayCards:
    shown: list[Card]
    total: int
    next_subject_id: int | None  # the subject of the first card not shown


def cards_to_explain_today(db: Database, user_id: int) -> TodayCards:
    """Empty backs others asked for in the user's active card subjects, oldest first, one query.

    A teacher or supervisor sees them; so does everyone else when the subject is 'together'
    or has no teacher or supervisor. Only the first few cards and the total are read.
    """
    rows = db.execute(
        "SELECT c.id, c.subject_id, c.front, c.reading, s.card_reading, s.name AS subject_name,"
        " u.name AS asker, COUNT(*) OVER () AS total"
        " FROM cards c"
        " JOIN subjects s ON s.id = c.subject_id"
        " JOIN subject_members m ON m.subject_id = s.id AND m.user_id = ? AND m.left_at IS NULL"
        " JOIN users u ON u.id = c.created_by"
        " WHERE s.cards_enabled = 1 AND s.archived_at IS NULL"
        " AND c.back = '' AND c.created_by <> ?"
        " AND (s.kind = 'together' OR m.role = 'helper'"
        " OR NOT EXISTS (SELECT 1 FROM subject_members h WHERE h.subject_id = s.id"
        " AND h.role = 'helper' AND h.left_at IS NULL))"
        " ORDER BY c.id LIMIT ?",
        (user_id, user_id, TODAY_SHOWN + 1),
    ).rows
    if not rows:
        return TodayCards([], 0, None)
    hidden = rows[TODAY_SHOWN:]
    return TodayCards(
        rows[:TODAY_SHOWN],
        int(rows[0]["total"]),  # type: ignore[arg-type]
        int(hidden[0]["subject_id"]) if hidden else None,  # type: ignore[arg-type]
    )


def uses_cards(db: Database, user_id: int) -> bool:
    """Whether the user is in a live, unarchived subject that has cards turned on."""
    return bool(
        db.execute(
            "SELECT 1 FROM subject_members m JOIN subjects s ON s.id = m.subject_id"
            " WHERE m.user_id = ? AND m.left_at IS NULL AND s.cards_enabled = 1"
            " AND s.archived_at IS NULL LIMIT 1",
            (user_id,),
        ).rows
    )
