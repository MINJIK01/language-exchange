"""The subjects a user takes part in, for the list screen."""

from app.core.db import Database, Value


def list_user_subjects(db: Database, user_id: int) -> list[dict[str, Value]]:
    """Subjects the user currently takes part in with their role, newest first."""
    return db.execute(
        "SELECT s.id AS id, s.name AS name, s.kind AS kind, s.archived_at AS archived_at,"
        " m.role AS role"
        " FROM subject_members m JOIN subjects s ON s.id = m.subject_id"
        " WHERE m.user_id = ? AND m.left_at IS NULL ORDER BY s.id DESC",
        (user_id,),
    ).rows
