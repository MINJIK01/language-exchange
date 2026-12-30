"""Task lists for the today screen and the all-tasks screen."""

from datetime import date, timedelta

from app.core.db import Database, Value
from app.tasks.service import VISIBLE_ASSIGNMENT

PAGE_SIZE = 50
MISSED_WINDOW_DAYS = 7

# Only subjects the viewer currently takes part in and that are not archived.
_MY_ACTIVE = (
    "FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
    " JOIN subjects s ON s.id = t.subject_id"
    " LEFT JOIN subject_goals g ON g.id = t.goal_id"
    " JOIN subject_members me ON me.subject_id = s.id AND me.user_id = ?"
    " AND me.left_at IS NULL"
)
_SELECT = (
    "SELECT t.id AS task_id, t.subject_id AS subject_id, t.title AS title,"
    " t.due_date AS due_date, s.name AS subject_name, a.status AS status,"
    " a.user_id AS assignee_id, t.range_start AS range_start, t.range_end AS range_end,"
    " g.unit AS range_unit"
)
_LIVE = f" AND s.archived_at IS NULL AND {VISIBLE_ASSIGNMENT}"


def list_today(db: Database, user_id: int, today: date) -> list[dict[str, Value]]:
    """My tasks due today, missed within the last 7 days, or to redo."""
    oldest = (today - timedelta(days=MISSED_WINDOW_DAYS)).isoformat()
    return db.execute(
        f"{_SELECT} {_MY_ACTIVE} WHERE a.user_id = ?{_LIVE}"
        " AND (a.status = 'redo' OR (a.status = 'todo' AND t.due_date >= ? AND t.due_date <= ?))"
        " ORDER BY t.due_date, t.id",
        (user_id, user_id, oldest, today.isoformat()),
    ).rows


def list_to_review(db: Database, user_id: int) -> list[dict[str, Value]]:
    """Submitted work by other people in my subjects, oldest due date first."""
    return db.execute(
        f"{_SELECT}, u.name AS submitter_name {_MY_ACTIVE}"
        f" JOIN users u ON u.id = a.user_id WHERE a.user_id != ? AND a.status = 'submitted'{_LIVE}"
        " ORDER BY t.due_date, t.id, a.id",
        (user_id, user_id),
    ).rows


def _mine(db: Database, user_id: int, where: str, order: str, limit: str = "", params=()):
    return db.execute(
        f"{_SELECT} {_MY_ACTIVE} WHERE a.user_id = ?{_LIVE} AND {where} ORDER BY {order}{limit}",
        (user_id, user_id, *params),
    ).rows


def list_to_do(db: Database, user_id: int) -> list[dict[str, Value]]:
    """My todo and redo tasks, soonest due first (missed ones come first)."""
    return _mine(db, user_id, "a.status IN ('todo', 'redo')", "t.due_date, t.id")


def list_submitted(db: Database, user_id: int) -> list[dict[str, Value]]:
    return _mine(db, user_id, "a.status = 'submitted'", "t.due_date, t.id")


def list_approved(db: Database, user_id: int, page: int) -> tuple[list[dict[str, Value]], bool]:
    """One page of approved tasks, latest first, and whether a next page exists."""
    rows = _mine(
        db,
        user_id,
        "a.status = 'approved'",
        "t.due_date DESC, t.id DESC",
        " LIMIT ? OFFSET ?",
        (PAGE_SIZE + 1, (page - 1) * PAGE_SIZE),
    )
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE
