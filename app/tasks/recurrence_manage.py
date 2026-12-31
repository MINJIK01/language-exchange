"""Changing and stopping a repeat; only dates after today that nobody submitted are touched."""

from datetime import date, timedelta

from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.goals.service import current_goal
from app.tasks.recurrence import (
    InvalidAmount,
    InvalidEnd,
    NoWeekdays,
    _create_date,
)
from app.tasks.recurrence_dates import (
    WINDOW_DAYS_AHEAD,
    occurrence_dates,
    weekdays_text,
)
from app.tasks.recurrence_dates import parse_weekdays as parse_weekdays_text
from app.tasks.service import normalize_description, normalize_question, normalize_title


class RecurrenceNotFound(LookupError):
    """No such repeat in the subject, or this user may not do that to it."""


# Tasks of repeat ? on a day after the given one (?) that nobody has submitted work for.
_UNTOUCHED = (
    "recurrence_id = ? AND occurrence_date > ? AND NOT EXISTS (SELECT 1 FROM task_submissions s"
    " JOIN task_assignments x ON x.id = s.assignment_id WHERE x.task_id = tasks.id)"
)


def find_recurrence(db: Database, subject_id: int, recurrence_id: int) -> dict[str, Value] | None:
    rows = db.execute(
        "SELECT * FROM task_recurrences WHERE id = ? AND subject_id = ?",
        (recurrence_id, subject_id),
    ).rows
    return rows[0] if rows else None


def find_editable(
    db: Database, clock: Clock, user_id: int, subject_id: int, recurrence_id: int
) -> dict[str, Value]:
    """The running repeat if the user made it; raise RecurrenceNotFound otherwise.

    A repeat whose end date has passed is not running, so it cannot be changed either.
    """
    rec = find_recurrence(db, subject_id, recurrence_id)
    if rec is None or rec["created_by"] != user_id or rec["stopped_at"] is not None:
        raise RecurrenceNotFound(recurrence_id)
    if (
        rec["end_date"] is not None
        and str(rec["end_date"]) < _today(db, clock, user_id).isoformat()
    ):
        raise RecurrenceNotFound(recurrence_id)
    return rec


def find_stoppable(
    db: Database, user_id: int, subject_id: int, recurrence_id: int
) -> dict[str, Value]:
    """The running repeat if the user made it or its subject; raise RecurrenceNotFound otherwise."""
    rec = find_recurrence(db, subject_id, recurrence_id)
    if rec is None or rec["stopped_at"] is not None:
        raise RecurrenceNotFound(recurrence_id)
    if rec["created_by"] != user_id:
        owner = db.execute("SELECT created_by FROM subjects WHERE id = ?", (subject_id,)).rows
        if not owner or owner[0]["created_by"] != user_id:
            raise RecurrenceNotFound(recurrence_id)
    return rec


def _today(db: Database, clock: Clock, user_id: int) -> date:
    rows = db.execute("SELECT timezone FROM users WHERE id = ?", (user_id,)).rows
    if not rows:
        raise RecurrenceNotFound(user_id)
    return local_today(clock, str(rows[0]["timezone"]))


def latest_today(db: Database, clock: Clock, user_id: int, subject_id: int) -> date:
    """The latest of the todays of the people in the subject (and the user), by their time zones.

    A task dated after that day is still in the future for everyone, so only those may change.
    """
    rows = db.execute(
        "SELECT u.timezone FROM users u WHERE u.id = ? OR u.id IN"
        " (SELECT user_id FROM subject_members WHERE subject_id = ? AND left_at IS NULL)",
        (user_id, subject_id),
    ).rows
    if not rows:
        raise RecurrenceNotFound(user_id)
    return max(local_today(clock, str(r["timezone"])) for r in rows)


def count_stoppable_tasks(
    db: Database, clock: Clock, user_id: int, subject_id: int, recurrence_id: int
) -> tuple[int, int]:
    """How many tasks stopping the repeat would delete, and how many comments go with them."""
    cutoff = latest_today(db, clock, user_id, subject_id).isoformat()
    row = db.execute(
        f"SELECT COUNT(*) AS n, (SELECT COUNT(*) FROM task_comments WHERE task_id IN"
        f" (SELECT id FROM tasks WHERE {_UNTOUCHED})) AS comments"
        f" FROM tasks WHERE {_UNTOUCHED}",
        (recurrence_id, cutoff, recurrence_id, cutoff),
    ).rows[0]
    return int(row["n"]), int(row["comments"])  # type: ignore[arg-type]


def _delete_statements(where: str, params: list[Value]) -> list[tuple[str, list[Value]]]:
    """Delete the matching tasks with their assignments and date records."""
    ids = f"SELECT id FROM tasks WHERE {where}"
    return [
        (f"DELETE FROM task_comments WHERE task_id IN ({ids})", params),
        (f"DELETE FROM recurrence_occurrences WHERE task_id IN ({ids})", params),
        (
            "DELETE FROM task_card_answers WHERE task_card_id IN"
            f" (SELECT id FROM task_cards WHERE task_id IN ({ids}))",
            params,
        ),
        (f"DELETE FROM task_cards WHERE task_id IN ({ids})", params),
        (f"DELETE FROM task_assignments WHERE task_id IN ({ids})", params),
        (f"DELETE FROM tasks WHERE {where}", params),
    ]


def stop_recurrence(
    db: Database, clock: Clock, user_id: int, subject_id: int, recurrence_id: int
) -> None:
    """Stop the repeat and delete its untouched tasks after the latest today, in one batch.

    Raise RecurrenceNotFound.
    """
    find_stoppable(db, user_id, subject_id, recurrence_id)
    today = latest_today(db, clock, user_id, subject_id)
    db.batch(
        [
            (
                "UPDATE task_recurrences SET stopped_at = COALESCE(stopped_at, ?) WHERE id = ?",
                [clock.now().isoformat(), recurrence_id],
            ),
            *_delete_statements(_UNTOUCHED, [recurrence_id, today.isoformat()]),
        ]
    )


def update_recurrence(
    db: Database,
    clock: Clock,
    user_id: int,
    subject_id: int,
    recurrence_id: int,
    title: str,
    description: str,
    question: str | None,
    weekdays: frozenset[int],
    end: date | None,
    amount: int | None,
) -> None:
    """Change the repeat and bring its untouched tasks after today in line with it.

    Dates that no longer fit are deleted, new dates (up to 6 days ahead) are made, and the
    others take the new title, description and question (a question a helper attached stays).
    Raise RecurrenceNotFound, NoWeekdays, InvalidEnd, InvalidAmount, or the title, description
    or question errors of a task.
    """
    rec = find_editable(db, clock, user_id, subject_id, recurrence_id)
    clean_title = normalize_title(title)
    clean_description = normalize_description(description)
    clean_question = normalize_question(question)
    if not weekdays:
        raise NoWeekdays(weekdays)
    start = date.fromisoformat(str(rec["start_date"]))
    if end is not None and end < start:
        raise InvalidEnd(end)
    if amount is not None:
        goal = current_goal(db, subject_id)
        if goal is None or goal["total"] is None or not 1 <= amount <= int(goal["total"]):  # type: ignore[arg-type]
            raise InvalidAmount(amount)
    today = latest_today(db, clock, user_id, subject_id)
    iso_today = today.isoformat()
    end_text = end.isoformat() if end else None
    days_text = weekdays_text(weekdays)
    fits = "CAST(strftime('%w', occurrence_date) AS INTEGER)"
    # strftime %w counts Sunday as 0; the repeat counts Monday as 0.
    kept = ", ".join(str((d + 1) % 7) for d in sorted(weekdays))
    not_fitting = f"({fits} NOT IN ({kept}) OR (? IS NOT NULL AND occurrence_date > ?))"
    # Dates that newly fit but are not after today must not be filled in later by materialize,
    # so they get an empty record. Tomorrow is left out: the repeat makes that one itself below.
    old_days = parse_weekdays_text(str(rec["weekdays"]))
    old_end = date.fromisoformat(str(rec["end_date"])) if rec["end_date"] else None
    marks: list[tuple[str, list[Value]]] = []
    for day in occurrence_dates(weekdays, start, end, start, today):
        if day in occurrence_dates(old_days, start, old_end, day, day):
            continue
        marks.append(
            (
                "INSERT INTO recurrence_occurrences (recurrence_id, occ_date, task_id)"
                " VALUES (?, ?, NULL) ON CONFLICT (recurrence_id, occ_date) DO NOTHING",
                [recurrence_id, day.isoformat()],
            )
        )
    db.batch(
        [
            (
                "UPDATE task_recurrences SET title = ?, description = ?, question = ?,"
                " weekdays = ?, end_date = ?, per_amount = ? WHERE id = ?",
                [
                    clean_title,
                    clean_description,
                    clean_question,
                    days_text,
                    end_text,
                    amount,
                    recurrence_id,
                ],
            ),
            *marks,
            *_delete_statements(
                f"{_UNTOUCHED} AND {not_fitting}",
                [recurrence_id, iso_today, end_text, end_text],
            ),
            (
                f"UPDATE tasks SET title = ?, description = ? WHERE {_UNTOUCHED}",
                [clean_title, clean_description, recurrence_id, iso_today],
            ),
            # A question a helper attached stays; the others follow the repeat and its maker.
            (
                "UPDATE tasks SET question = ?, question_by = CASE WHEN ? IS NULL THEN NULL"
                f" ELSE created_by END WHERE {_UNTOUCHED}"
                " AND (question_by IS NULL OR question_by = created_by)",
                [clean_question, clean_question, recurrence_id, iso_today],
            ),
        ]
    )
    fresh = find_recurrence(db, subject_id, recurrence_id)
    made = {
        str(r["occ_date"])
        for r in db.execute(
            "SELECT occ_date FROM recurrence_occurrences WHERE recurrence_id = ?",
            (recurrence_id,),
        ).rows
    }
    for day in occurrence_dates(
        parse_weekdays_text(days_text),
        start,
        end,
        today + timedelta(days=1),
        today + timedelta(days=WINDOW_DAYS_AHEAD),
    ):
        if day.isoformat() not in made and not _create_date(db, clock, fresh, day):  # type: ignore[arg-type]
            break
