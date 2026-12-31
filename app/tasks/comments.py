"""Comments on a task: leave, list and delete your own."""

import unicodedata

from app.core.clock import Clock
from app.core.db import Database, Value
from app.tasks.times import local_date

BODY_MAX_LENGTH = 500
SHOWN = 20


class InvalidComment(ValueError):
    """The text is empty, too long or has control characters."""


def normalize_comment(raw: str) -> str:
    """NFC, LF newlines, tabs as spaces; raise InvalidComment unless 1..500 characters."""
    text = unicodedata.normalize("NFC", raw).replace("\r\n", "\n").replace("\t", " ").strip()
    if not 1 <= len(text) <= BODY_MAX_LENGTH:
        raise InvalidComment(raw)
    if not any(not c.isspace() and unicodedata.category(c) != "Cf" for c in text):
        raise InvalidComment(raw)
    if any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
        raise InvalidComment(raw)
    return text


def task_in_subject(db: Database, subject_id: int, task_id: int) -> bool:
    return bool(
        db.execute(
            "SELECT 1 FROM tasks WHERE id = ? AND subject_id = ?", (task_id, subject_id)
        ).rows
    )


def count_comments(db: Database, task_id: int) -> int:
    rows = db.execute("SELECT COUNT(*) AS n FROM task_comments WHERE task_id = ?", (task_id,)).rows
    return int(rows[0]["n"])  # type: ignore[arg-type]


def add_comment(
    db: Database, clock: Clock, user_id: int, subject_id: int, task_id: int, body: str
) -> int | None:
    """Save a comment and return its id; None if the task is not in the subject."""
    text = normalize_comment(body)
    rows = db.execute(
        "INSERT INTO task_comments (task_id, user_id, body, created_at)"
        " SELECT id, ?, ?, ? FROM tasks WHERE id = ? AND subject_id = ? RETURNING id",
        (user_id, text, clock.now().isoformat(), task_id, subject_id),
    ).rows
    return int(rows[0]["id"]) if rows else None  # type: ignore[arg-type]


def delete_comment(db: Database, comment_id: int) -> None:
    """Hard delete; the caller has checked who owns it."""
    db.execute("DELETE FROM task_comments WHERE id = ?", (comment_id,))


def owner_of(db: Database, comment_id: int) -> tuple[int, int] | None:
    """(author id, task id) of the comment, or None if it does not exist."""
    rows = db.execute("SELECT user_id, task_id FROM task_comments WHERE id = ?", (comment_id,)).rows
    if not rows:
        return None
    return int(rows[0]["user_id"]), int(rows[0]["task_id"])  # type: ignore[arg-type]


def list_comments(db: Database, task_id: int, tz_name: str = "UTC") -> list[dict[str, Value]]:
    """Every comment on the task, oldest first, with the author's name and local date."""
    rows = db.execute(
        "SELECT c.id, c.user_id, c.body, c.created_at, u.name FROM task_comments c"
        " JOIN users u ON u.id = c.user_id WHERE c.task_id = ? ORDER BY c.id",
        (task_id,),
    ).rows
    for row in rows:
        row["day"] = local_date(str(row["created_at"]), tz_name)
    return rows
