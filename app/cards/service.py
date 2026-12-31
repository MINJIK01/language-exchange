"""Study cards: validation, adding, filling, permissions and the card lists."""

import unicodedata
from dataclasses import dataclass

from app.core.clock import Clock
from app.core.db import Database, Value

FRONT_MAX_LENGTH = 200
BACK_MAX_LENGTH = 1000
EXAMPLE_MAX_LENGTH = 1000
MEMO_MAX_LENGTH = 1000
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
    return _clean(raw, "front", FRONT_MAX_LENGTH, required=True)


def validate_back(raw: str) -> str:
    return _clean(raw, "back", BACK_MAX_LENGTH)


def validate_example(raw: str) -> str:
    return _clean(raw, "example", EXAMPLE_MAX_LENGTH)


def validate_memo(raw: str) -> str:
    return _clean(raw, "memo", MEMO_MAX_LENGTH)


# Permissions. kind is the subject's kind, role the member's stored role.
# 'together' has no teacher or supervisor: everyone is a peer.
#
#   kind      who             add  fill             edit/delete
#   learn     learner         yes  no               own (created or filled)
#   learn     teacher(helper) yes  yes              any
#   solo      learner         yes  yes (own cards)  any
#   solo      supervisor      no   no               no
#   together  everyone        yes  others' cards    own (created or filled)


def can_add(kind: str, role: str) -> bool:
    return not (kind == "solo" and role == "helper")


def can_fill(kind: str, role: str, user_id: int, card: Card) -> bool:
    if kind == "learn":
        return role == "helper"
    if kind == "solo":
        return role == "learner"
    return card["created_by"] != user_id


def _is_author(user_id: int, card: Card) -> bool:
    return user_id in (card["created_by"], card["filled_by"])


def can_edit(kind: str, role: str, user_id: int, card: Card) -> bool:
    if kind == "learn":
        return role == "helper" or _is_author(user_id, card)
    if kind == "solo":
        return role == "learner"
    return _is_author(user_id, card)


can_delete = can_edit


def cards_enabled(db: Database, subject_id: int) -> bool:
    rows = db.execute("SELECT cards_enabled FROM subjects WHERE id = ?", (subject_id,)).rows
    return bool(rows and rows[0]["cards_enabled"])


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
        reading.strip(),
    )
    now = clock.now().isoformat()
    filled = (user_id, now) if values[1] else (None, None)
    rows = db.execute(
        "INSERT INTO cards (subject_id, front, back, example, memo, reading,"
        " created_by, created_at, filled_by, filled_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (subject_id, front) DO NOTHING RETURNING id",
        (subject_id, *values, user_id, now, *filled),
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
    reading: str = "",
) -> Card | None:
    """Fill a card whose back is empty. Return the card, or None if someone filled it first."""
    clean_back = _clean(back, "back", BACK_MAX_LENGTH, required=True)
    rows = db.execute(
        "UPDATE cards SET back = ?, example = ?, memo = ?, reading = ?,"
        " filled_by = ?, filled_at = ?"
        " WHERE id = ? AND subject_id = ? AND back = '' RETURNING *",
        (
            clean_back,
            validate_example(example),
            validate_memo(memo),
            reading.strip(),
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
    subject_id: int,
    card_id: int,
    front: str,
    back: str,
    example: str = "",
    memo: str = "",
    reading: str = "",
) -> AddResult:
    """Change a card by hand (marks it edited). A front that another card has returns that id."""
    values = (
        validate_front(front),
        validate_back(back),
        validate_example(example),
        validate_memo(memo),
        reading.strip(),
    )
    taken = db.execute(
        "SELECT id FROM cards WHERE subject_id = ? AND front = ? AND id <> ?",
        (subject_id, values[0], card_id),
    ).rows
    if taken:
        return AddResult(int(taken[0]["id"]), False)  # type: ignore[arg-type]
    rows = db.execute(
        "UPDATE cards SET front = ?, back = ?, example = ?, memo = ?, reading = ?, edited = 1"
        " WHERE id = ? AND subject_id = ? RETURNING id",
        (*values, card_id, subject_id),
    ).rows
    if not rows:
        raise CardNotFound(card_id)
    return AddResult(card_id, True)


def delete_card(db: Database, subject_id: int, card_id: int) -> None:
    rows = db.execute(
        "DELETE FROM cards WHERE id = ? AND subject_id = ? RETURNING id", (card_id, subject_id)
    ).rows
    if not rows:
        raise CardNotFound(card_id)


@dataclass(frozen=True)
class CardLists:
    to_explain: list[Card]  # empty backs the viewer may fill
    waiting: list[Card]  # the viewer's own empty backs that someone else fills
    cards: list[Card]  # filled cards, newest first, one page
    has_more: bool


def list_cards(
    db: Database, subject_id: int, user_id: int, kind: str, role: str, page: int = 1
) -> CardLists:
    """The three card groups in two queries, however many cards there are."""
    empty = db.execute(
        "SELECT * FROM cards WHERE subject_id = ? AND back = '' ORDER BY id", (subject_id,)
    ).rows
    to_explain = [c for c in empty if can_fill(kind, role, user_id, c)]
    waiting = [
        c for c in empty if not can_fill(kind, role, user_id, c) and c["created_by"] == user_id
    ]
    page = max(page, 1)
    filled = db.execute(
        "SELECT * FROM cards WHERE subject_id = ? AND back <> '' ORDER BY id DESC LIMIT ? OFFSET ?",
        (subject_id, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE),
    ).rows
    return CardLists(to_explain, waiting, filled[:PAGE_SIZE], len(filled) > PAGE_SIZE)
