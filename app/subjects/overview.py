"""The subjects a user takes part in, for the list screen."""

from datetime import date

from app.core.db import Database, Value
from app.tasks import buckets
from app.tasks.queries import load_items


def list_user_subjects(db: Database, user_id: int) -> list[dict[str, Value]]:
    """Subjects the user currently takes part in with their role, newest first."""
    return db.execute(
        "SELECT s.id AS id, s.name AS name, s.kind AS kind, s.archived_at AS archived_at,"
        " m.role AS role, (SELECT COUNT(*) FROM subject_members x"
        " WHERE x.subject_id = s.id AND x.left_at IS NULL) AS member_count"
        " FROM subject_members m JOIN subjects s ON s.id = m.subject_id"
        " WHERE m.user_id = ? AND m.left_at IS NULL ORDER BY s.id DESC",
        (user_id,),
    ).rows


def subject_counts(db: Database, user_id: int, today: date) -> dict[int, tuple[int, int]]:
    """Per subject id: (tasks to do now, tasks to review). One query for all subjects."""
    counts: dict[int, tuple[int, int]] = {}
    for item in load_items(db, user_id, today):
        now, review = counts.get(item.subject_id, (0, 0))
        counts[item.subject_id] = (
            now + (item.info.bucket == buckets.NOW),
            review + (item.info.bucket == buckets.TO_REVIEW),
        )
    return counts
