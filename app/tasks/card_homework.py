"""Card homework: a task that asks learners to work through a chosen set of study cards."""

import unicodedata
from datetime import date
from functools import cache

from app.auth.service import get_user, normalize_name_lenient
from app.cards.service import CardNotFound, cards_enabled
from app.core.clock import Clock
from app.core.db import Database, DatabaseError, Value
from app.core.i18n import MESSAGES_DIR, Translator, load_messages
from app.subjects.service import SubjectArchived, SubjectNotFound, get_subject
from app.tasks.service import create_task, normalize_title

KINDS = ("meaning", "sentence")
MIN_CARDS = 1
MAX_CARDS = 20


class InvalidCardHomework(ValueError):
    """The kind or the number of cards is wrong, or a card is chosen twice."""


class CardsNotEnabled(Exception):
    """The subject does not use cards."""


@cache
def _translator() -> Translator:
    return Translator(load_messages(MESSAGES_DIR))


def auto_title(lang: str, kind: str, count: int) -> str:
    return _translator().t(lang, f"tasks.card_homework.title.{kind}", count=count)


def create_card_homework(
    db: Database,
    clock: Clock,
    subject_id: int,
    creator_id: int,
    kind: str,
    card_ids: list[int],
    due_date: date | None,
    title: str = "",
    description: str = "",
) -> dict[str, Value]:
    """Create a card homework task in one batch, with a line per card as it is now.

    A blank title becomes an automatic one in the creator's language. Raise
    InvalidCardHomework, SubjectNotFound, SubjectArchived, CardsNotEnabled, CardNotFound,
    or the errors of create_task.
    """
    if kind not in KINDS or not MIN_CARDS <= len(card_ids) <= MAX_CARDS:
        raise InvalidCardHomework(kind)
    if len(set(card_ids)) != len(card_ids):
        raise InvalidCardHomework(card_ids)
    user = get_user(db, creator_id)
    subject = get_subject(db, subject_id)
    if user is None or subject is None:
        raise SubjectNotFound(subject_id)
    if subject["archived_at"] is not None:
        raise SubjectArchived(subject_id)
    if not cards_enabled(db, subject_id):
        raise CardsNotEnabled(subject_id)
    marks = ", ".join("?" for _ in card_ids)
    found = db.execute(
        f"SELECT COUNT(*) AS n FROM cards WHERE subject_id = ? AND id IN ({marks})",
        (subject_id, *card_ids),
    ).rows[0]["n"]
    if found != len(card_ids):
        raise CardNotFound(card_ids)
    clean_title = (
        normalize_title(title)
        if normalize_name_lenient(title)
        else auto_title(str(user["lang"]), kind, len(card_ids))
    )
    lines: list[tuple[str, tuple[Value, ...]]] = [
        (
            "INSERT INTO task_cards (task_id, card_id, front, reading, position)"
            " VALUES ((SELECT MAX(id) FROM tasks), ?,"
            " (SELECT front FROM cards WHERE id = ? AND subject_id = ?),"
            " (SELECT reading FROM cards WHERE id = ? AND subject_id = ?), ?)",
            (card_id, card_id, subject_id, card_id, subject_id, position),
        )
        for position, card_id in enumerate(card_ids, start=1)
    ]
    try:
        return create_task(
            db,
            clock,
            creator_id,
            subject_id,
            clean_title,
            description,
            due_date,
            homework_kind=kind,
            extra=lines,
        )
    except DatabaseError:
        # A card deleted since the check leaves a NULL front, which undoes the whole batch.
        left = db.execute(
            f"SELECT COUNT(*) AS n FROM cards WHERE subject_id = ? AND id IN ({marks})",
            (subject_id, *card_ids),
        ).rows[0]["n"]
        if left != len(card_ids):
            raise CardNotFound(card_ids) from None
        raise


MEANING_MAX_LENGTH = 1000
SENTENCE_MAX_LENGTH = 500
ANSWER_PREFIX = "answer_"


class UnknownCard(LookupError):
    """An answer is for a card that is not a line of the task."""


class InvalidAnswers(ValueError):
    """Some answers are blank, too long or have control characters; `blank` has their ids."""

    def __init__(self, blank: set[int]) -> None:
        super().__init__(blank)
        self.blank = blank


def task_cards(db: Database, task_id: int, kind: str | None) -> list[dict[str, Value]]:
    """The lines of the task in the chosen order.

    Only a sentence task carries the card's current meaning; a meaning task never reads it.
    """
    meaning = (
        "(SELECT c.back FROM cards c WHERE c.id = tc.card_id) AS back"
        if kind == "sentence"
        else "'' AS back"
    )
    return db.execute(
        f"SELECT tc.id, tc.front, tc.reading, tc.position, {meaning}"
        " FROM task_cards tc WHERE tc.task_id = ? ORDER BY tc.position",
        (task_id,),
    ).rows


def clean_answer(raw: str, limit: int) -> str:
    """NFC, LF newlines, tabs as spaces, trimmed; "" when blank, too long or has control chars."""
    text = unicodedata.normalize("NFC", raw).replace("\r\n", "\n").replace("\t", " ").strip()
    if len(text) > limit or any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
        return ""
    return text


def check_answers(
    db: Database, task_id: int, kind: str, raw: dict[int, str]
) -> list[tuple[int, str]]:
    """Clean answers in card order. Raise UnknownCard for a card not in the task, and
    InvalidAnswers when a line is missing, blank or too long."""
    lines = task_cards(db, task_id, None)
    known = {int(line["id"]) for line in lines}  # type: ignore[arg-type]
    if set(raw) - known:
        raise UnknownCard(set(raw) - known)
    limit = MEANING_MAX_LENGTH if kind == "meaning" else SENTENCE_MAX_LENGTH
    clean = {line_id: clean_answer(raw.get(line_id, ""), limit) for line_id in known}
    blank = {line_id for line_id, text in clean.items() if not text}
    if blank:
        raise InvalidAnswers(blank)
    return [(int(line["id"]), clean[int(line["id"])]) for line in lines]  # type: ignore[arg-type]


def answers_by_submission(db: Database, task_id: int) -> dict[int, list[dict[str, Value]]]:
    """Every answer of the task as front and answer pairs, by submission, in card order."""
    rows = db.execute(
        "SELECT a.submission_id, a.task_card_id, tc.front, tc.reading, a.body,"
        " (SELECT c.back FROM cards c WHERE c.id = tc.card_id) AS back, t.homework_kind AS kind"
        " FROM task_card_answers a JOIN task_cards tc ON tc.id = a.task_card_id"
        " JOIN tasks t ON t.id = tc.task_id WHERE tc.task_id = ?"
        " ORDER BY a.submission_id, tc.position",
        (task_id,),
    ).rows
    grouped: dict[int, list[dict[str, Value]]] = {}
    for row in rows:
        grouped.setdefault(int(row["submission_id"]), []).append(row)  # type: ignore[arg-type]
    return grouped


def attach_answers(
    db: Database, task_id: int, submissions: list[dict[str, object]], key: str = "id"
) -> None:
    """Give each submission of a card task an `answers` list."""
    grouped = answers_by_submission(db, task_id)
    for s in submissions:
        s["answers"] = grouped.get(int(s[key]), [])  # type: ignore[call-overload]
