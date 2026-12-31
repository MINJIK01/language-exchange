"""Card homework: a task that asks learners to work through a chosen set of study cards."""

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
