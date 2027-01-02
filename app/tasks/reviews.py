"""Confirming a submission or asking for it again, guarded against concurrent changes."""

import unicodedata

from app.core.clock import Clock
from app.core.db import Database, Value
from app.tasks.service import VISIBLE_ASSIGNMENT
from app.tasks.times import local_time

COMMENT_MAX_LENGTH = 500
RESULT_STATUS = {"approve": "approved", "redo": "redo"}


class InvalidComment(ValueError):
    """The comment is too long, has control characters, or is missing for a redo."""


class Stale(Exception):
    """The submission is no longer the latest one waiting for review, or was already reviewed."""


def normalize_comment(raw: str, *, required: bool) -> str:
    """NFC, LF newlines, tabs as spaces; raise InvalidComment."""
    text = unicodedata.normalize("NFC", raw).replace("\r\n", "\n").replace("\t", " ").strip()
    if any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
        raise InvalidComment(raw)
    if len(text) > COMMENT_MAX_LENGTH:
        raise InvalidComment(raw)
    if required and not any(not c.isspace() and unicodedata.category(c) != "Cf" for c in text):
        raise InvalidComment(raw)
    return text


def find_submission(
    db: Database, subject_id: int, task_id: int, submission_id: int
) -> dict[str, Value] | None:
    """The submission with its assignee if it belongs to this task of this subject."""
    rows = db.execute(
        "SELECT s.id, s.assignment_id, a.user_id FROM task_submissions s"
        " JOIN task_assignments a ON a.id = s.assignment_id"
        " JOIN tasks t ON t.id = a.task_id"
        f" WHERE s.id = ? AND t.id = ? AND t.subject_id = ? AND {VISIBLE_ASSIGNMENT}",
        (submission_id, task_id, subject_id),
    ).rows
    return rows[0] if rows else None


def review(
    db: Database,
    clock: Clock,
    reviewer_id: int,
    subject_id: int,
    task_id: int,
    submission_id: int,
    action: str,
    comment: str,
) -> None:
    """Approve or ask for a redo; raise Stale and change nothing if it no longer applies.

    The insert checks everything in one statement (latest submission, status submitted,
    not the author's own) and the UNIQUE submission_id lets only one reviewer win.
    """
    clean = normalize_comment(comment, required=action == "redo")
    status = RESULT_STATUS[action]
    results = db.batch(
        [
            (
                "INSERT INTO task_reviews (submission_id, reviewer_id, result, comment, created_at)"
                " SELECT s.id, ?, ?, ?, ? FROM task_submissions s"
                " JOIN task_assignments a ON a.id = s.assignment_id"
                " JOIN tasks t ON t.id = a.task_id"
                f" WHERE s.id = ? AND t.id = ? AND t.subject_id = ? AND {VISIBLE_ASSIGNMENT}"
                " AND a.user_id != ? AND a.status = 'submitted'"
                " AND s.id = (SELECT MAX(id) FROM task_submissions WHERE assignment_id = a.id)"
                " ON CONFLICT (submission_id) DO NOTHING RETURNING id",
                (
                    reviewer_id,
                    status,
                    clean,
                    clock.now().isoformat(),
                    submission_id,
                    task_id,
                    subject_id,
                    reviewer_id,
                ),
            ),
            (
                "UPDATE task_assignments SET status = ? WHERE status = 'submitted'"
                " AND id = (SELECT assignment_id FROM task_submissions WHERE id = ?)"
                " AND ? = (SELECT MAX(id) FROM task_submissions"
                " WHERE assignment_id = task_assignments.id)"
                " AND EXISTS (SELECT 1 FROM task_reviews WHERE submission_id = ?"
                " AND reviewer_id = ? AND result = ?)",
                (status, submission_id, submission_id, submission_id, reviewer_id, status),
            ),
            *_fill_meanings(clock, reviewer_id, subject_id, task_id, submission_id, action),
        ]
    )
    if not results[0].rows:
        raise Stale(submission_id)


def _fill_meanings(
    clock: Clock, reviewer_id: int, subject_id: int, task_id: int, submission_id: int, action: str
) -> list[tuple[str, tuple[Value, ...]]]:
    """The statement that gives cards with no meaning the confirmed answer, by its writer.

    Only a confirmed meaning task fills. A card that already has a meaning, or is deleted,
    stays as it is, so the answer confirmed first wins.
    """
    if action != "approve":
        return []
    answer = (
        "SELECT ans.body FROM task_card_answers ans JOIN task_cards tc ON tc.id = ans.task_card_id"
        " WHERE ans.submission_id = ? AND tc.card_id = cards.id"
    )
    return [
        (
            "UPDATE cards SET back = (" + answer + "), filled_by = (SELECT a.user_id"
            " FROM task_submissions s JOIN task_assignments a ON a.id = s.assignment_id"
            " WHERE s.id = ?), filled_at = ?"
            " WHERE subject_id = ? AND back = '' AND EXISTS (" + answer + ")"
            " AND EXISTS (SELECT 1 FROM tasks WHERE id = ? AND homework_kind = 'meaning')"
            " AND EXISTS (SELECT 1 FROM task_reviews WHERE submission_id = ?"
            " AND reviewer_id = ? AND result = 'approved')",
            (
                submission_id,
                submission_id,
                clock.now().isoformat(),
                subject_id,
                submission_id,
                task_id,
                submission_id,
                reviewer_id,
            ),
        )
    ]


def others_submissions(
    db: Database, task_id: int, viewer_id: int, tz_name: str
) -> list[dict[str, object]]:
    """Other people's assignments that have submissions, each with its submissions newest first."""
    rows = db.execute(
        "SELECT a.id AS assignment_id, a.status, u.name AS author, a.user_id,"
        " s.id AS submission_id, s.body, s.link, s.submitted_on,"
        " r.result, r.comment, r.created_at AS reviewed_at, ru.name AS reviewer,"
        " (s.id = (SELECT MAX(id) FROM task_submissions WHERE assignment_id = a.id)) AS latest"
        " FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        " JOIN users u ON u.id = a.user_id"
        " JOIN task_submissions s ON s.assignment_id = a.id"
        " LEFT JOIN task_reviews r ON r.submission_id = s.id"
        " LEFT JOIN users ru ON ru.id = r.reviewer_id"
        " WHERE a.task_id = ? AND a.user_id != ?"
        " AND (a.status = 'approved' OR EXISTS (SELECT 1 FROM subject_members m"
        " WHERE m.subject_id = t.subject_id AND m.user_id = a.user_id"
        " AND m.role = 'learner' AND m.left_at IS NULL))"
        " ORDER BY a.id, s.id DESC",
        (task_id, viewer_id),
    ).rows
    groups: dict[int, dict[str, object]] = {}
    for row in rows:
        group = groups.setdefault(
            int(row["assignment_id"]),  # type: ignore[arg-type]
            {
                "author": row["author"],
                "user_id": row["user_id"],
                "status": row["status"],
                "submissions": [],
            },
        )
        item = dict(row)
        item["reviewed_at_local"] = (
            local_time(str(row["reviewed_at"]), tz_name) if row["reviewed_at"] else None
        )
        group["submissions"].append(item)  # type: ignore[attr-defined]
    return list(groups.values())
