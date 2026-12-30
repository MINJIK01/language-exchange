"""Repeating tasks: creating them (the dates themselves are made elsewhere)."""

from datetime import date

from app.auth.service import get_user
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.goals.service import current_goal
from app.subjects.service import SubjectNotFound, get_subject
from app.tasks import ranges
from app.tasks.recurrence_dates import occurrence_dates, per_amount, weekdays_text
from app.tasks.service import normalize_description, normalize_question, normalize_title

MAX_ACTIVE = 20

# A repeat is running when it is not stopped and has not ended before the given day (?).
ACTIVE = "stopped_at IS NULL AND (end_date IS NULL OR end_date >= ?)"


class NoWeekdays(ValueError):
    """No weekday (0 to 6) was chosen."""


class InvalidStart(ValueError):
    """The start date is missing or before today."""


class InvalidEnd(ValueError):
    """The end date is not a date or is before the start date."""


class InvalidAmount(ValueError):
    """The amount is not a positive whole number, or the subject has no total to split."""


class TooManyRecurrences(Exception):
    """The subject already has 20 running repeats."""


def parse_weekdays(raw: list[str]) -> frozenset[int]:
    """Form values '0'..'6' to a set; raise NoWeekdays when empty or not a weekday."""
    days = {int(v) for v in raw if v.isascii() and v.isdigit() and 0 <= int(v) <= 6}
    if not days:
        raise NoWeekdays(raw)
    return frozenset(days)


def suggested_amount(
    db: Database, subject_id: int, weekdays: frozenset[int], start: date
) -> tuple[dict[str, Value], int] | None:
    """The current goal and the amount per date to reach it by its target date, or None.

    Needs a total and a target date that still has repeat dates left from `start`.
    """
    goal = current_goal(db, subject_id)
    if goal is None or goal["total"] is None or not goal["target_date"]:
        return None
    target = date.fromisoformat(str(goal["target_date"]))
    dates = occurrence_dates(weekdays, start, target, start, target)
    remaining = int(goal["total"]) - ranges.next_start(db, int(goal["id"])) + 1  # type: ignore[arg-type]
    amount = per_amount(remaining, len(dates))
    return (goal, amount) if amount > 0 else None


def create_recurrence(
    db: Database,
    clock: Clock,
    user_id: int,
    subject_id: int,
    title: str,
    description: str,
    question: str | None,
    weekdays: frozenset[int],
    start: date | None,
    end: date | None,
    amount: int | None,
) -> dict[str, Value]:
    """Store a repeat. Blank amount means repeating without an amount (NULL).

    Raise NoWeekdays, InvalidStart, InvalidEnd, InvalidAmount, TooManyRecurrences.
    """
    clean_title = normalize_title(title)
    clean_description = normalize_description(description)
    clean_question = normalize_question(question)
    if not weekdays:
        raise NoWeekdays(weekdays)
    user = get_user(db, user_id)
    if user is None:
        raise SubjectNotFound(user_id)
    today = local_today(clock, str(user["timezone"]))
    if start is None or start < today:
        raise InvalidStart(start)
    if end is not None and end < start:
        raise InvalidEnd(end)
    if get_subject(db, subject_id) is None:
        raise SubjectNotFound(subject_id)
    goal = current_goal(db, subject_id)
    goal_id = None
    if goal is not None and goal["total"] is not None:
        goal_id = int(goal["id"])  # type: ignore[arg-type]
    if amount is not None and (goal_id is None or not 1 <= amount <= int(goal["total"])):  # type: ignore[index,arg-type]
        raise InvalidAmount(amount)
    rows = db.execute(
        "INSERT INTO task_recurrences (subject_id, created_by, title, description, question,"
        " weekdays, start_date, end_date, per_amount, goal_id, created_at)"
        " SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?"
        f" WHERE (SELECT COUNT(*) FROM task_recurrences WHERE subject_id = ? AND {ACTIVE}) < ?"
        " RETURNING *",
        (
            subject_id,
            user_id,
            clean_title,
            clean_description,
            clean_question,
            weekdays_text(weekdays),
            start.isoformat(),
            end.isoformat() if end else None,
            amount,
            goal_id,
            clock.now().isoformat(),
            subject_id,
            today.isoformat(),
            MAX_ACTIVE,
        ),
    ).rows
    if not rows:
        raise TooManyRecurrences(subject_id)
    return rows[0]
