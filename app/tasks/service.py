"""Tasks: creating them and assigning them to learners."""

import unicodedata
from datetime import date

from app.auth.service import InvalidName, get_user, normalize_name, normalize_name_lenient
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.subjects.service import _EMOJI_PARTS, SubjectNotFound, get_subject
from app.tasks.ranges import resolve_new

TITLE_MAX_LENGTH = 80
DESCRIPTION_MAX_LENGTH = 2000
QUESTION_MAX_LENGTH = 200

# Leaving, being removed or no longer being a learner hides a person's unconfirmed
# assignments from lists.
# Use in a query that aliases task_assignments as `a` and tasks as `t`.
VISIBLE_ASSIGNMENT = (
    "(a.status = 'approved' OR EXISTS ("
    "SELECT 1 FROM subject_members m"
    " WHERE m.subject_id = t.subject_id AND m.user_id = a.user_id"
    " AND m.role = 'learner' AND m.left_at IS NULL))"
)


class InvalidDescription(ValueError):
    """The description is too long or has control characters."""


class InvalidQuestion(ValueError):
    """The question is too long or has characters a title may not have."""


class InvalidDueDate(ValueError):
    """The due date is missing, before today or more than a year away."""


def normalize_title(raw: str) -> str:
    """Subject-name rules, up to 80 characters; raise InvalidName."""
    return normalize_name(raw, TITLE_MAX_LENGTH, _EMOJI_PARTS)


def normalize_question(raw: str | None) -> str | None:
    """Title rules up to 200 characters; blank means no question (None). Raise InvalidQuestion."""
    if not normalize_name_lenient(raw or ""):
        return None
    try:
        return normalize_name(raw or "", QUESTION_MAX_LENGTH, _EMOJI_PARTS)
    except InvalidName as error:
        raise InvalidQuestion(raw) from error


def normalize_description(raw: str) -> str:
    """NFC, LF newlines, tabs as spaces; raise InvalidDescription on other control characters."""
    text = unicodedata.normalize("NFC", raw).replace("\r\n", "\n").replace("\t", " ").strip()
    if any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
        raise InvalidDescription(raw)
    if len(text) > DESCRIPTION_MAX_LENGTH:
        raise InvalidDescription(raw)
    return text


def validate_due_date(due: date | None, today: date) -> date:
    """Required, from today to one year from today."""
    if due is None:
        raise InvalidDueDate(due)
    try:
        last = today.replace(year=today.year + 1)
    except ValueError:  # Feb 29
        last = today.replace(year=today.year + 1, day=28)
    if not today <= due <= last:
        raise InvalidDueDate(due)
    return due


def create_task(
    db: Database,
    clock: Clock,
    user_id: int,
    subject_id: int,
    title: str,
    description: str,
    due_date: date | None,
    range_start: int | None = None,
    range_end: int | None = None,
    question: str | None = None,
    homework_kind: str | None = None,
    extra: list[tuple[str, tuple[Value, ...]]] | None = None,
) -> dict[str, Value]:
    """Create a task and an assignment for every current learner in one batch.

    `extra` statements run in the same batch after the assignments; they may use
    `(SELECT MAX(id) FROM tasks)` for the new task's id.

    With a current goal that has a total, the range is stored too: the end is optional and
    the start defaults to one after the furthest end used. Raise InvalidRange.
    """
    clean_title = normalize_title(title)
    clean_description = normalize_description(description)
    clean_question = normalize_question(question)
    user = get_user(db, user_id)
    if user is None:
        raise SubjectNotFound(user_id)
    due = validate_due_date(due_date, local_today(clock, str(user["timezone"])))
    if get_subject(db, subject_id) is None:
        raise SubjectNotFound(subject_id)
    goal_id, start, end = resolve_new(db, subject_id, range_start, range_end)
    results = db.batch(
        [
            (
                "INSERT INTO tasks (subject_id, created_by, title, description, due_date,"
                " created_at, goal_id, range_start, range_end, question, question_by,"
                " homework_kind)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING *",
                (
                    subject_id,
                    user_id,
                    clean_title,
                    clean_description,
                    due.isoformat(),
                    clock.now().isoformat(),
                    goal_id,
                    start,
                    end,
                    clean_question,
                    user_id if clean_question else None,
                    homework_kind,
                ),
            ),
            (
                "INSERT INTO task_assignments (task_id, user_id)"
                " SELECT (SELECT MAX(id) FROM tasks), user_id FROM subject_members"
                " WHERE subject_id = ? AND role = 'learner' AND left_at IS NULL",
                (subject_id,),
            ),
            *(extra or []),
        ]
    )
    return results[0].rows[0]


def ensure_assignments(
    db: Database, clock: Clock, user_id: int, subject_id: int | None = None
) -> None:
    """Give a current learner the tasks they lack whose due date has not passed for them."""
    user = get_user(db, user_id)
    if user is None:
        return
    today = local_today(clock, str(user["timezone"])).isoformat()
    sql = (
        "INSERT INTO task_assignments (task_id, user_id)"
        " SELECT t.id, m.user_id FROM tasks t"
        " JOIN subject_members m ON m.subject_id = t.subject_id"
        " WHERE m.user_id = ? AND m.role = 'learner' AND m.left_at IS NULL"
        " AND (t.due_date IS NULL OR t.due_date >= ?)"
    )
    params: list[Value] = [user_id, today]
    if subject_id is not None:
        sql += " AND t.subject_id = ?"
        params.append(subject_id)
    sql += " ON CONFLICT (task_id, user_id) DO NOTHING"
    db.execute(sql, params)


def list_subject_tasks(db: Database, subject_id: int, today: date) -> list[dict[str, Value]]:
    """Tasks of a subject, nearest due date first and past ones below, with submission counts."""
    rows = db.execute(
        "SELECT t.id AS id, t.title AS title, t.due_date AS due_date,"
        " COUNT(a.id) AS total,"
        " COALESCE(SUM(a.status IN ('submitted', 'approved')), 0) AS submitted"
        " FROM tasks t"
        " LEFT JOIN task_assignments a ON a.task_id = t.id AND "
        + VISIBLE_ASSIGNMENT
        + " WHERE t.subject_id = ? GROUP BY t.id",
        (subject_id,),
    ).rows
    iso = today.isoformat()

    def order(row: dict[str, Value]) -> tuple[int, str, int]:
        due = row["due_date"]
        if due is None:
            return (1, "", int(row["id"]))  # type: ignore[arg-type]
        if str(due) >= iso:
            return (0, str(due), int(row["id"]))  # type: ignore[arg-type]
        # past ones: most recent due date first
        flipped = "".join(chr(0x10FFFF - ord(c)) for c in str(due))
        return (2, flipped, int(row["id"]))  # type: ignore[arg-type]

    return sorted(rows, key=order)
