"""Repeating tasks: creating them (the dates themselves are made elsewhere)."""

import logging
from datetime import date, timedelta

from app.auth.service import get_user
from app.core.clock import Clock, local_today
from app.core.db import Database, DatabaseError, Value
from app.goals.service import current_goal
from app.subjects.service import SubjectNotFound, get_subject
from app.tasks import ranges
from app.tasks.recurrence_dates import (
    WINDOW_DAYS_AHEAD,
    WINDOW_DAYS_BACK,
    amount_for,
    next_range,
    occurrence_dates,
    weekdays_text,
)
from app.tasks.recurrence_dates import parse_weekdays as parse_weekdays_text
from app.tasks.service import normalize_description, normalize_question, normalize_title
from app.tasks.times import local_date

logger = logging.getLogger(__name__)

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
    days = {int(v) for v in raw if v in {"0", "1", "2", "3", "4", "5", "6"}}
    if not days:
        raise NoWeekdays(raw)
    return frozenset(days)


def suggestion_basis(db: Database, subject_id: int) -> tuple[dict[str, Value], int, date] | None:
    """The current goal, the numbers left and its target date, or None without a total or date."""
    goal = current_goal(db, subject_id)
    if goal is None or goal["total"] is None or not goal["target_date"]:
        return None
    target = date.fromisoformat(str(goal["target_date"]))
    remaining = int(goal["total"]) - ranges.next_start(db, int(goal["id"])) + 1  # type: ignore[arg-type]
    return goal, remaining, target


def suggested_amount(
    db: Database,
    subject_id: int,
    weekdays: frozenset[int],
    start: date,
    end: date | None = None,
) -> tuple[dict[str, Value], int] | None:
    """The current goal and the amount per date to reach it by its target date, or None.

    Dates run from `start` to the target date, or to `end` when that is earlier.
    """
    basis = suggestion_basis(db, subject_id)
    if basis is None:
        return None
    goal, remaining, target = basis
    amount = amount_for(remaining, weekdays, start, end, target)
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


def _learners_on(db: Database, subject_id: int, day: date) -> list[int]:
    """Learners taking part on `day` (by each person's own time zone)."""
    rows = db.execute(
        "SELECT m.user_id AS user_id, m.joined_at AS joined_at, m.left_at AS left_at,"
        " u.timezone AS timezone FROM subject_members m JOIN users u ON u.id = m.user_id"
        " WHERE m.subject_id = ? AND m.role = 'learner'",
        (subject_id,),
    ).rows
    out = []
    for r in rows:
        tz = str(r["timezone"])
        if date.fromisoformat(local_date(str(r["joined_at"]), tz)) > day:
            continue
        left = r["left_at"]
        if left is not None and date.fromisoformat(local_date(str(left), tz)) <= day:
            continue
        out.append(int(r["user_id"]))  # type: ignore[arg-type]
    return out


def _amount_range(
    db: Database, rec: dict[str, Value]
) -> tuple[bool, int | None, int | None, int | None]:
    """(has_numbers_left, goal_id, range_start, range_end) for the repeat's next date.

    Without an amount, or when the subject's goal has no total, the date gets no range.
    """
    if rec["per_amount"] is None:
        goal = current_goal(db, int(rec["subject_id"]))  # type: ignore[arg-type]
        return True, (int(goal["id"]) if goal else None), None, None  # type: ignore[arg-type]
    goal_id, start, _ = ranges.resolve_new(db, int(rec["subject_id"]), None, None)  # type: ignore[arg-type]
    goal = current_goal(db, int(rec["subject_id"]))  # type: ignore[arg-type]
    if goal is None or goal["total"] is None:
        return True, goal_id, None, None
    nxt = ranges.next_start(db, int(goal["id"]))  # type: ignore[arg-type]
    step = next_range(nxt, int(rec["per_amount"]), int(goal["total"]))  # type: ignore[arg-type]
    if step is None:
        return False, goal_id, None, None
    return True, goal_id, step[0], step[1]


def _create_date(db: Database, clock: Clock, rec: dict[str, Value], day: date) -> bool:
    """Make one date's task, assignments and record in a single batch; False if no numbers left."""
    rid = int(rec["id"])  # type: ignore[arg-type]
    sid = int(rec["subject_id"])  # type: ignore[arg-type]
    iso = day.isoformat()
    left, goal_id, start, end = _amount_range(db, rec)
    if not left:
        db.execute(
            "UPDATE task_recurrences SET stopped_at = COALESCE(stopped_at, ?) WHERE id = ?",
            (clock.now().isoformat(), rid),
        )
        return False
    no_record = (
        "NOT EXISTS (SELECT 1 FROM recurrence_occurrences WHERE recurrence_id = ? AND occ_date = ?)"
    )
    statements: list[tuple[str, list[Value]]] = [
        (
            "INSERT INTO tasks (subject_id, created_by, title, description, due_date, created_at,"
            " goal_id, range_start, range_end, question, question_by, recurrence_id,"
            " occurrence_date)"
            f" SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE {no_record}",
            [
                sid,
                rec["created_by"],
                rec["title"],
                rec["description"] or "",
                iso,
                clock.now().isoformat(),
                goal_id if start is not None else None,
                start,
                end,
                rec["question"],
                rec["created_by"] if rec["question"] else None,
                rid,
                iso,
                rid,
                iso,
            ],
        )
    ]
    for user_id in _learners_on(db, sid, day):
        statements.append(
            (
                "INSERT INTO task_assignments (task_id, user_id)"
                " SELECT id, ? FROM tasks WHERE recurrence_id = ? AND occurrence_date = ?"
                " ON CONFLICT (task_id, user_id) DO NOTHING",
                [user_id, rid, iso],
            )
        )
    statements.append(
        (
            "INSERT INTO recurrence_occurrences (recurrence_id, occ_date, task_id)"
            " SELECT ?, ?, (SELECT id FROM tasks WHERE recurrence_id = ? AND occurrence_date = ?)"
            f" WHERE {no_record} ON CONFLICT (recurrence_id, occ_date) DO NOTHING",
            [rid, iso, rid, iso, rid, iso],
        )
    )
    if end is not None:
        goal = current_goal(db, sid)
        if goal is not None and goal["total"] is not None and end >= int(goal["total"]):  # type: ignore[arg-type]
            statements.append(
                (
                    "UPDATE task_recurrences SET stopped_at = COALESCE(stopped_at, ?)"
                    " WHERE id = ? AND EXISTS (SELECT 1 FROM tasks WHERE recurrence_id = ?"
                    " AND occurrence_date = ? AND range_end = ?)",
                    [clock.now().isoformat(), rid, rid, iso, end],
                )
            )
    db.batch(statements)
    return True


def materialize(db: Database, clock: Clock, user: dict[str, Value], subject_ids: list[int]) -> None:
    """Make the tasks of repeats that are missing from 30 days ago to 6 days ahead.

    The window is the viewer's own today. Each date is one batch, so it exists whole or not at
    all; a database failure is logged and the next open carries on from there.
    """
    if not subject_ids:
        return
    tz = str(user["timezone"])
    today = local_today(clock, tz)
    lo = today - timedelta(days=WINDOW_DAYS_BACK)
    hi = today + timedelta(days=WINDOW_DAYS_AHEAD)
    marks = ", ".join("?" for _ in subject_ids)
    try:
        recs = db.execute(
            "SELECT r.*, s.unarchived_at AS unarchived_at FROM task_recurrences r"
            " JOIN subjects s ON s.id = r.subject_id"
            f" WHERE r.subject_id IN ({marks}) AND s.archived_at IS NULL"
            " AND r.stopped_at IS NULL AND (r.end_date IS NULL OR r.end_date >= ?)"
            " ORDER BY r.id",
            (*subject_ids, lo.isoformat()),
        ).rows
    except DatabaseError:
        logger.warning("Could not look up repeats", exc_info=True)
        return
    for rec in recs:
        first = lo
        if rec["unarchived_at"] is not None:
            first = max(first, date.fromisoformat(local_date(str(rec["unarchived_at"]), tz)))
        end = date.fromisoformat(str(rec["end_date"])) if rec["end_date"] else None
        days = occurrence_dates(
            parse_weekdays_text(str(rec["weekdays"])),
            date.fromisoformat(str(rec["start_date"])),
            end,
            first,
            hi,
        )
        try:
            done = {
                str(r["occ_date"])
                for r in db.execute(
                    "SELECT occ_date FROM recurrence_occurrences WHERE recurrence_id = ?",
                    (rec["id"],),
                ).rows
            }
            for day in days:
                if day.isoformat() not in done and not _create_date(db, clock, rec, day):
                    break
        except DatabaseError:
            logger.warning("Could not make repeat %s", rec["id"], exc_info=True)
