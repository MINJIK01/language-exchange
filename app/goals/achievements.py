"""Submitting that the final goal is reached, and confirming it.

Each learner submits on their own. The rules match `app.tasks.submissions` and
`app.tasks.reviews`; the text checks and the review wording are reused from there.
"""

from dataclasses import dataclass

from app.auth.service import get_user
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.tasks.reviews import RESULT_STATUS, InvalidComment, Stale, normalize_comment
from app.tasks.submissions import (
    SUBMITTABLE,
    InvalidBody,
    InvalidLink,
    NotSubmittable,
    normalize_body,
    normalize_link,
)
from app.tasks.times import local_time

__all__ = [
    "InvalidBody",
    "InvalidComment",
    "InvalidLink",
    "NotLearner",
    "NotSubmittable",
    "Stale",
    "Summary",
    "find_goal",
    "find_submission",
    "list_submissions",
    "learners",
    "others_submissions",
    "pending_for_review",
    "review",
    "submit",
    "summary",
]

# Use in a query that aliases goal_achievements as `a` and subject_goals as `g`.
VISIBLE_ACHIEVEMENT = (
    "(a.status = 'approved' OR EXISTS (SELECT 1 FROM subject_members m"
    " WHERE m.subject_id = g.subject_id AND m.user_id = a.user_id"
    " AND m.role = 'learner' AND m.left_at IS NULL))"
)


class NotLearner(LookupError):
    """The user is not a current learner of a goal of this subject."""


@dataclass(frozen=True)
class Summary:
    achieved: int
    total: int


def find_goal(db: Database, subject_id: int, goal_id: int) -> dict[str, Value] | None:
    rows = db.execute(
        "SELECT * FROM subject_goals WHERE id = ? AND subject_id = ?", (goal_id, subject_id)
    ).rows
    return rows[0] if rows else None


def submit(
    db: Database,
    clock: Clock,
    user_id: int,
    subject_id: int,
    goal_id: int,
    body: str,
    link: str,
) -> dict[str, Value]:
    """Add a submission and mark the learner's achievement submitted.

    Raise NotLearner for a missing goal or a non-learner, NotSubmittable once approved or
    when the goal has ended.
    """
    goal = find_goal(db, subject_id, goal_id)
    user = get_user(db, user_id)
    if goal is None or user is None:
        raise NotLearner(goal_id)
    learner = db.execute(
        "SELECT 1 FROM subject_members WHERE subject_id = ? AND user_id = ?"
        " AND role = 'learner' AND left_at IS NULL",
        (subject_id, user_id),
    ).rows
    if not learner:
        raise NotLearner(goal_id)
    if goal["ended_at"] is not None:
        raise NotSubmittable(goal_id)
    clean_body = normalize_body(body)
    clean_link = normalize_link(link)
    today = local_today(clock, str(user["timezone"])).isoformat()
    marks = ",".join("?" for _ in SUBMITTABLE)
    results = db.batch(
        [
            (
                "INSERT OR IGNORE INTO goal_achievements (goal_id, user_id) VALUES (?, ?)",
                (goal_id, user_id),
            ),
            (
                "INSERT INTO goal_achievement_submissions (achievement_id, body, link,"
                " submitted_on, created_at) SELECT id, ?, ?, ?, ? FROM goal_achievements"
                f" WHERE goal_id = ? AND user_id = ? AND status IN ({marks}) RETURNING *",
                (
                    clean_body,
                    clean_link,
                    today,
                    clock.now().isoformat(),
                    goal_id,
                    user_id,
                    *SUBMITTABLE,
                ),
            ),
            (
                "UPDATE goal_achievements SET status = 'submitted'"
                f" WHERE goal_id = ? AND user_id = ? AND status IN ({marks})",
                (goal_id, user_id, *SUBMITTABLE),
            ),
        ]
    )
    if not results[1].rows:
        raise NotSubmittable(goal_id)
    return results[1].rows[0]


def find_submission(
    db: Database, subject_id: int, goal_id: int, submission_id: int
) -> dict[str, Value] | None:
    """The submission with its author if it belongs to this goal of this subject."""
    rows = db.execute(
        "SELECT s.id, s.achievement_id, a.user_id FROM goal_achievement_submissions s"
        " JOIN goal_achievements a ON a.id = s.achievement_id"
        " JOIN subject_goals g ON g.id = a.goal_id"
        f" WHERE s.id = ? AND g.id = ? AND g.subject_id = ? AND {VISIBLE_ACHIEVEMENT}",
        (submission_id, goal_id, subject_id),
    ).rows
    return rows[0] if rows else None


def review(
    db: Database,
    clock: Clock,
    reviewer_id: int,
    subject_id: int,
    goal_id: int,
    submission_id: int,
    action: str,
    comment: str,
) -> None:
    """Confirm or ask for a redo; raise Stale and change nothing if it no longer applies.

    A goal that has ended can still be confirmed, but no redo is asked for: it cannot be
    submitted again.
    """
    clean = normalize_comment(comment, required=action == "redo")
    status = RESULT_STATUS[action]
    results = db.batch(
        [
            (
                "INSERT INTO goal_achievement_reviews"
                " (submission_id, reviewer_id, result, comment, created_at)"
                " SELECT s.id, ?, ?, ?, ? FROM goal_achievement_submissions s"
                " JOIN goal_achievements a ON a.id = s.achievement_id"
                " JOIN subject_goals g ON g.id = a.goal_id"
                f" WHERE s.id = ? AND g.id = ? AND g.subject_id = ? AND {VISIBLE_ACHIEVEMENT}"
                " AND a.user_id != ? AND a.status = 'submitted'"
                " AND (? = 'approved' OR g.ended_at IS NULL)"
                " AND s.id = (SELECT MAX(id) FROM goal_achievement_submissions"
                " WHERE achievement_id = a.id)"
                " AND EXISTS (SELECT 1 FROM subject_members r WHERE r.subject_id = g.subject_id"
                " AND r.user_id = ? AND r.left_at IS NULL)"
                " ON CONFLICT (submission_id) DO NOTHING RETURNING id",
                (
                    reviewer_id,
                    status,
                    clean,
                    clock.now().isoformat(),
                    submission_id,
                    goal_id,
                    subject_id,
                    reviewer_id,
                    status,
                    reviewer_id,
                ),
            ),
            (
                "UPDATE goal_achievements SET status = ? WHERE status = 'submitted'"
                " AND id = (SELECT achievement_id FROM goal_achievement_submissions"
                " WHERE id = ?)"
                " AND ? = (SELECT MAX(id) FROM goal_achievement_submissions"
                " WHERE achievement_id = goal_achievements.id)"
                " AND EXISTS (SELECT 1 FROM goal_achievement_reviews WHERE submission_id = ?"
                " AND reviewer_id = ? AND result = ?)",
                (status, submission_id, submission_id, submission_id, reviewer_id, status),
            ),
        ]
    )
    if not results[0].rows:
        raise Stale(submission_id)


def list_submissions(
    db: Database, goal_id: int, user_id: int, tz_name: str = "UTC"
) -> list[dict[str, Value]]:
    """The user's own submissions for the goal, oldest first, with each review."""
    rows = db.execute(
        "SELECT s.*, r.result, r.comment, r.created_at AS reviewed_at, ru.name AS reviewer"
        " FROM goal_achievement_submissions s"
        " JOIN goal_achievements a ON a.id = s.achievement_id"
        " LEFT JOIN goal_achievement_reviews r ON r.submission_id = s.id"
        " LEFT JOIN users ru ON ru.id = r.reviewer_id"
        " WHERE a.goal_id = ? AND a.user_id = ? ORDER BY s.id",
        (goal_id, user_id),
    ).rows
    for row in rows:
        row["reviewed_at_local"] = (
            local_time(str(row["reviewed_at"]), tz_name) if row["reviewed_at"] else None
        )
    return rows


def my_status(db: Database, goal_id: int, user_id: int) -> str:
    rows = db.execute(
        "SELECT status FROM goal_achievements WHERE goal_id = ? AND user_id = ?",
        (goal_id, user_id),
    ).rows
    return str(rows[0]["status"]) if rows else "todo"


def others_submissions(
    db: Database, goal_id: int, viewer_id: int, tz_name: str
) -> list[dict[str, object]]:
    """Other people's achievements with submissions, each with its submissions newest first."""
    rows = db.execute(
        "SELECT a.id AS achievement_id, a.status, u.name AS author, a.user_id,"
        " s.id AS submission_id, s.body, s.link, s.submitted_on,"
        " r.result, r.comment, r.created_at AS reviewed_at, ru.name AS reviewer,"
        " (s.id = (SELECT MAX(id) FROM goal_achievement_submissions"
        " WHERE achievement_id = a.id)) AS latest"
        " FROM goal_achievements a JOIN subject_goals g ON g.id = a.goal_id"
        " JOIN users u ON u.id = a.user_id"
        " JOIN goal_achievement_submissions s ON s.achievement_id = a.id"
        " LEFT JOIN goal_achievement_reviews r ON r.submission_id = s.id"
        " LEFT JOIN users ru ON ru.id = r.reviewer_id"
        f" WHERE a.goal_id = ? AND a.user_id != ? AND {VISIBLE_ACHIEVEMENT}"
        " ORDER BY a.id, s.id DESC",
        (goal_id, viewer_id),
    ).rows
    groups: dict[int, dict[str, object]] = {}
    for row in rows:
        group = groups.setdefault(
            int(row["achievement_id"]),  # type: ignore[arg-type]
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


def learners(db: Database, subject_id: int, goal_id: int) -> list[dict[str, Value]]:
    """The subject's current learners with their status for the goal, in joining order."""
    return db.execute(
        "SELECT u.id AS user_id, u.name, COALESCE(a.status, 'todo') AS status"
        " FROM subject_members m JOIN users u ON u.id = m.user_id"
        " LEFT JOIN goal_achievements a ON a.user_id = m.user_id AND a.goal_id = ?"
        " WHERE m.subject_id = ? AND m.role = 'learner' AND m.left_at IS NULL ORDER BY m.id",
        (goal_id, subject_id),
    ).rows


def summary(db: Database, subject_id: int, goal_id: int | None = None) -> Summary:
    """How many of the subject's current learners reached the goal ('3명 가운데 1명').

    Counts the current goal unless goal_id is given. Without a goal the total is 0.
    """
    if goal_id is None:
        rows = db.execute(
            "SELECT id FROM subject_goals WHERE subject_id = ? AND ended_at IS NULL",
            (subject_id,),
        ).rows
        if not rows:
            return Summary(0, 0)
        goal_id = int(rows[0]["id"])  # type: ignore[arg-type]
    row = db.execute(
        "SELECT COUNT(*) AS total, COUNT(a.id) AS achieved FROM subject_members m"
        " LEFT JOIN goal_achievements a ON a.user_id = m.user_id AND a.goal_id = ?"
        " AND a.status = 'approved'"
        " WHERE m.subject_id = ? AND m.role = 'learner' AND m.left_at IS NULL",
        (goal_id, subject_id),
    ).rows[0]
    return Summary(int(row["achieved"]), int(row["total"]))  # type: ignore[arg-type]


def pending_for_review(db: Database, user_id: int) -> list[dict[str, Value]]:
    """Waiting achievements of other learners that the user may confirm, oldest first.

    Covers the user's active subjects, including goals that have ended. One row per
    achievement, with the goal text and the subject and author names.
    """
    return db.execute(
        "SELECT g.id AS goal_id, g.subject_id AS subject_id, g.text AS goal_text,"
        " g.ended_at AS ended_at, s.name AS subject_name, u.name AS author, a.id AS achievement_id"
        " FROM goal_achievements a JOIN subject_goals g ON g.id = a.goal_id"
        " JOIN subjects s ON s.id = g.subject_id AND s.archived_at IS NULL"
        " JOIN subject_members me ON me.subject_id = s.id AND me.user_id = ?"
        " AND me.left_at IS NULL"
        " JOIN users u ON u.id = a.user_id"
        f" WHERE a.status = 'submitted' AND a.user_id != ? AND {VISIBLE_ACHIEVEMENT}"
        " ORDER BY g.id, a.id",
        (user_id, user_id),
    ).rows
