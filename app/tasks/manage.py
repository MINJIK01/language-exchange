"""Editing and deleting a task; only the person who made it may."""

from datetime import date

from app.auth.service import get_user
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.tasks.ranges import InvalidRange, RangeLocked, check_range, next_start
from app.tasks.service import (
    normalize_description,
    normalize_question,
    normalize_title,
    validate_due_date,
)


class TaskNotFound(LookupError):
    """No such task in the subject, or the user did not create it."""


class DueDateLocked(Exception):
    """The due date has passed for the creator, so it can no longer change."""


class QuestionLocked(Exception):
    """Somebody already submitted work, so the question stays."""


class HasSubmissions(Exception):
    """Somebody already submitted work, so the task stays."""


def find_task(db: Database, subject_id: int, task_id: int) -> dict[str, Value] | None:
    rows = db.execute(
        "SELECT * FROM tasks WHERE id = ? AND subject_id = ?", (task_id, subject_id)
    ).rows
    return rows[0] if rows else None


def find_own_task(db: Database, user_id: int, subject_id: int, task_id: int) -> dict[str, Value]:
    """The task if the user created it in this subject; raise TaskNotFound otherwise."""
    task = find_task(db, subject_id, task_id)
    if task is None or task["created_by"] != user_id:
        raise TaskNotFound(task_id)
    return task


def creator_today(db: Database, clock: Clock, user_id: int) -> date:
    user = get_user(db, user_id)
    if user is None:
        raise TaskNotFound(user_id)
    return local_today(clock, str(user["timezone"]))


def due_is_locked(task: dict[str, Value], today: date) -> bool:
    return today > date.fromisoformat(str(task["due_date"]))


def update_task(
    db: Database,
    clock: Clock,
    user_id: int,
    subject_id: int,
    task_id: int,
    title: str,
    description: str,
    due_date: date | None,
    change_range: bool = False,
    range_start: int | None = None,
    range_end: int | None = None,
    question: str | None = None,
    change_question: bool = False,
) -> None:
    """Change title and description; the due date only while it has not passed.

    Raise InvalidName, InvalidDescription, InvalidDueDate, DueDateLocked or TaskNotFound.
    Once the due date has passed, due_date must be None or the current date.
    With change_range, the range (both blank clears it) is checked against the task's own
    goal total; raise InvalidRange, or RangeLocked when it differs and someone submitted.
    With change_question, the question (blank clears it) is replaced; raise InvalidQuestion, or
    QuestionLocked when it differs and someone submitted.
    """
    task = find_own_task(db, user_id, subject_id, task_id)
    clean_title = normalize_title(title)
    clean_description = normalize_description(description)
    today = creator_today(db, clock, user_id)
    current = date.fromisoformat(str(task["due_date"]))
    if due_is_locked(task, today):
        if due_date not in (None, current):
            raise DueDateLocked(task_id)
        new_due = current
    else:
        new_due = current if due_date == current else validate_due_date(due_date, today)
    sets = "title = ?, description = ?, due_date = ?"
    params: list[Value] = [clean_title, clean_description, new_due.isoformat()]
    range_locked = False
    if change_range and (range_start, range_end) != (task["range_start"], task["range_end"]):
        if task["goal_id"] is None:
            raise InvalidRange((range_start, range_end))
        if has_submissions(db, task_id):
            raise RangeLocked(task_id)
        total = db.execute("SELECT total FROM subject_goals WHERE id = ?", (task["goal_id"],))
        if range_start is None and range_end is not None:
            range_start = task["range_start"] or next_start(db, int(task["goal_id"]))  # type: ignore[arg-type]
        checked = check_range(range_start, range_end, int(total.rows[0]["total"] or 0))  # type: ignore[arg-type]
        sets += ", range_start = ?, range_end = ?"
        params += [checked[0], checked[1]] if checked else [None, None]
        range_locked = True
    question_sets = ""
    question_params: list[Value] = []
    if change_question and not question_is_helpers(task):
        clean_question = normalize_question(question)
        if clean_question != task["question"]:
            if has_submissions(db, task_id):
                raise QuestionLocked(task_id)
            question_sets = ", question = ?, question_by = ?"
            question_params = [clean_question, user_id if clean_question else None]
    where = "WHERE id = ? AND subject_id = ? AND created_by = ?"
    key = (task_id, subject_id, user_id)
    if range_locked or question_sets:
        where_locked = f"{where} AND {_NO_SUBMISSIONS}"
        if question_sets:
            # A helper may attach a question while this saves; that one is not overwritten.
            result = db.execute(
                f"UPDATE tasks SET {sets}{question_sets} {where_locked}"
                " AND (question_by IS NULL OR question_by = created_by)",
                (*params, *question_params, *key, task_id),
            )
            if result.rows_affected:
                return
            if not range_locked and not _helper_attached(db, task_id):
                raise QuestionLocked(task_id)
        result = db.execute(f"UPDATE tasks SET {sets} {where_locked}", (*params, *key, task_id))
        if result.rows_affected == 0:
            raise RangeLocked(task_id) if range_locked else QuestionLocked(task_id)
        return
    db.execute(f"UPDATE tasks SET {sets} {where}", (*params, *key))


def _helper_attached(db: Database, task_id: int) -> bool:
    rows = db.execute(
        "SELECT 1 FROM tasks WHERE id = ? AND question_by IS NOT NULL"
        " AND question_by != created_by",
        (task_id,),
    ).rows
    return bool(rows)


def question_is_helpers(task: dict[str, Value]) -> bool:
    """A helper attached the question, so its creator can neither change nor clear it."""
    return task["question"] is not None and task["question_by"] not in (None, task["created_by"])


def can_attach_question(
    db: Database, user_id: int, subject_id: int, task: dict[str, Value]
) -> bool:
    """A helper of a non-together subject may attach a question to somebody else's task."""
    if task["created_by"] == user_id or task["homework_kind"]:
        return False
    rows = db.execute(
        "SELECT 1 FROM subject_members m JOIN subjects s ON s.id = m.subject_id"
        " WHERE m.subject_id = ? AND m.user_id = ? AND m.left_at IS NULL"
        " AND m.role = 'helper' AND s.kind != 'together'",
        (subject_id, user_id),
    ).rows
    return bool(rows)


def attach_question(
    db: Database, user_id: int, subject_id: int, task_id: int, question: str | None
) -> None:
    """Save the question (blank clears it) and who attached it; nothing else changes.

    Raise TaskNotFound when the user may not, InvalidQuestion, or QuestionLocked when
    somebody submitted.
    """
    task = find_task(db, subject_id, task_id)
    if task is None or not can_attach_question(db, user_id, subject_id, task):
        raise TaskNotFound(task_id)
    clean = normalize_question(question)
    if has_submissions(db, task_id):
        raise QuestionLocked(task_id)
    result = db.execute(
        "UPDATE tasks SET question = ?, question_by = ?"
        f" WHERE id = ? AND subject_id = ? AND {_NO_SUBMISSIONS}",
        (clean, user_id if clean else None, task_id, subject_id, task_id),
    )
    if result.rows_affected == 0:
        raise QuestionLocked(task_id)


def has_submissions(db: Database, task_id: int) -> bool:
    return bool(
        db.execute(
            "SELECT 1 FROM task_submissions s JOIN task_assignments a ON a.id = s.assignment_id"
            " WHERE a.task_id = ? LIMIT 1",
            (task_id,),
        ).rows
    )


_NO_SUBMISSIONS = (
    "NOT EXISTS (SELECT 1 FROM task_submissions s"
    " JOIN task_assignments x ON x.id = s.assignment_id WHERE x.task_id = ?)"
)


def delete_task(db: Database, user_id: int, subject_id: int, task_id: int) -> None:
    """Delete a task nobody has submitted work for, with its assignments, in one batch.

    Raise TaskNotFound, or HasSubmissions when anything was submitted.
    """
    find_own_task(db, user_id, subject_id, task_id)
    results = db.batch(
        [
            (
                f"DELETE FROM task_comments WHERE task_id = ? AND {_NO_SUBMISSIONS}",
                (task_id, task_id),
            ),
            (
                "UPDATE recurrence_occurrences SET task_id = NULL WHERE task_id = ?"
                f" AND {_NO_SUBMISSIONS}",
                (task_id, task_id),
            ),
            (
                "DELETE FROM task_card_answers WHERE task_card_id IN"
                f" (SELECT id FROM task_cards WHERE task_id = ?) AND {_NO_SUBMISSIONS}",
                (task_id, task_id),
            ),
            (
                f"DELETE FROM task_cards WHERE task_id = ? AND {_NO_SUBMISSIONS}",
                (task_id, task_id),
            ),
            (
                f"DELETE FROM task_assignments WHERE task_id = ? AND {_NO_SUBMISSIONS}",
                (task_id, task_id),
            ),
            (
                "DELETE FROM tasks WHERE id = ? AND subject_id = ? AND created_by = ?"
                f" AND {_NO_SUBMISSIONS}",
                (task_id, subject_id, user_id, task_id),
            ),
        ]
    )
    if results[5].rows_affected == 0:
        if find_task(db, subject_id, task_id) is None:
            raise TaskNotFound(task_id)
        raise HasSubmissions(task_id)
