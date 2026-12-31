"""Submitting work for an assignment, and submitting again."""

import unicodedata
from datetime import date
from urllib.parse import urlsplit

from app.auth.service import get_user
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.tasks.service import VISIBLE_ASSIGNMENT
from app.tasks.times import local_time

BODY_MAX_LENGTH = 5000
LINK_MAX_LENGTH = 2000
SUBMITTABLE = ("todo", "redo", "submitted")


class InvalidBody(ValueError):
    """The text is empty, too long or has control characters."""


class AnswerRequired(InvalidBody):
    """The task has a question and the answer is empty."""


class InvalidLink(ValueError):
    """The link is not one http or https address."""


class NotAssigned(LookupError):
    """The user has no visible assignment for the task."""


class NotSubmittable(Exception):
    """The assignment is already approved, so it takes no more submissions."""


def normalize_body(raw: str) -> str:
    """NFC, LF newlines, tabs as spaces; raise InvalidBody on other control characters."""
    text = unicodedata.normalize("NFC", raw).replace("\r\n", "\n").replace("\t", " ").strip()
    if not 1 <= len(text) <= BODY_MAX_LENGTH:
        raise InvalidBody(raw)
    if any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
        raise InvalidBody(raw)
    return text


def normalize_optional_body(raw: str) -> str:
    """Like normalize_body, but blank stays an empty string."""
    if not unicodedata.normalize("NFC", raw).strip():
        return ""
    return normalize_body(raw)


def normalize_link(raw: str) -> str | None:
    """None when blank; otherwise a single http(s) address, else raise InvalidLink."""
    link = unicodedata.normalize("NFC", raw).strip()
    if not link:
        return None
    if len(link) > LINK_MAX_LENGTH or not link.isprintable() or any(c.isspace() for c in link):
        raise InvalidLink(raw)
    try:
        parts = urlsplit(link)
        host = parts.hostname
    except ValueError:
        raise InvalidLink(raw) from None
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise InvalidLink(raw)
    return link


def find_assignment(db: Database, task_id: int, subject_id: int, user_id: int) -> dict[str, Value]:
    """The user's own assignment for the task; raise NotAssigned if there is none."""
    rows = db.execute(
        "SELECT a.* FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        f" WHERE a.task_id = ? AND t.subject_id = ? AND a.user_id = ? AND {VISIBLE_ASSIGNMENT}",
        (task_id, subject_id, user_id),
    ).rows
    if not rows:
        raise NotAssigned(task_id)
    return rows[0]


def list_submissions(
    db: Database, assignment_id: int, tz_name: str = "UTC"
) -> list[dict[str, Value]]:
    """Every submission for the assignment, oldest first, with its review if there is one."""
    rows = db.execute(
        "SELECT s.*, r.result, r.comment, r.created_at AS reviewed_at, ru.name AS reviewer"
        " FROM task_submissions s LEFT JOIN task_reviews r ON r.submission_id = s.id"
        " LEFT JOIN users ru ON ru.id = r.reviewer_id"
        " WHERE s.assignment_id = ? ORDER BY s.id",
        (assignment_id,),
    ).rows
    for row in rows:
        row["reviewed_at_local"] = (
            local_time(str(row["reviewed_at"]), tz_name) if row["reviewed_at"] else None
        )
    return rows


def submit(
    db: Database,
    clock: Clock,
    user_id: int,
    subject_id: int,
    task_id: int,
    body: str,
    link: str,
    answers: list[tuple[int, str]] | None = None,
) -> dict[str, Value]:
    """Add a submission, mark the assignment submitted and keep the first submission date.

    `answers` are a card task's (task card id, text) pairs, saved with the submission.
    """
    assignment = find_assignment(db, task_id, subject_id, user_id)
    if assignment["status"] not in SUBMITTABLE:
        raise NotSubmittable(task_id)
    question = db.execute("SELECT question FROM tasks WHERE id = ?", (task_id,)).rows[0]["question"]
    if answers is not None:
        clean_body = ""
    elif question:
        if not body.strip():
            raise AnswerRequired(body)
        clean_body = normalize_body(body)
    else:
        clean_body = normalize_optional_body(body)
    clean_link = "" if answers is not None else normalize_link(link)
    user = get_user(db, user_id)
    if user is None:
        raise NotAssigned(task_id)
    today: date = local_today(clock, str(user["timezone"]))
    marks = ",".join("?" for _ in SUBMITTABLE)
    saves = [
        (
            "INSERT INTO task_card_answers (submission_id, task_card_id, body)"
            " SELECT (SELECT MAX(id) FROM task_submissions WHERE assignment_id = a.id), ?, ?"
            f" FROM task_assignments a WHERE a.id = ? AND a.status IN ({marks})",
            (card_id, text, assignment["id"], *SUBMITTABLE),
        )
        for card_id, text in answers or []
    ]
    results = db.batch(
        [
            (
                "INSERT INTO task_submissions (assignment_id, body, link, submitted_on,"
                " created_at) SELECT id, ?, ?, ?, ? FROM task_assignments"
                f" WHERE id = ? AND status IN ({marks}) RETURNING *",
                (
                    clean_body,
                    clean_link,
                    today.isoformat(),
                    clock.now().isoformat(),
                    assignment["id"],
                    *SUBMITTABLE,
                ),
            ),
            *saves,
            (
                "UPDATE task_assignments SET status = 'submitted',"
                " first_submitted_on = COALESCE(first_submitted_on, ?)"
                f" WHERE id = ? AND status IN ({marks})",
                (today.isoformat(), assignment["id"], *SUBMITTABLE),
            ),
        ]
    )
    if not results[0].rows:
        raise NotSubmittable(task_id)
    return results[0].rows[0]
