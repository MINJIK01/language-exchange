"""Per-person progress on the current goal."""

from app.core.db import Database
from app.goals import service
from app.goals.progress import Progress, progress, split_ranges


def member_progress(db: Database, subject_id: int) -> dict[int, Progress]:
    """Progress of each learner still in the subject, keyed by user id.

    Only tasks of the current goal that are assigned to the person count.
    Empty if the subject has no current goal.
    """
    goal = service.current_goal(db, subject_id)
    if goal is None:
        return {}
    total = goal["total"] or 0
    members = db.execute(
        "SELECT user_id FROM subject_members"
        " WHERE subject_id = ? AND role = 'learner' AND left_at IS NULL ORDER BY user_id",
        (subject_id,),
    ).rows
    rows = db.execute(
        "SELECT a.user_id AS user_id, a.status AS status, t.range_start AS range_start,"
        " t.range_end AS range_end FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        " WHERE t.goal_id = ? AND t.range_start IS NOT NULL AND t.range_end IS NOT NULL",
        (goal["id"],),
    ).rows
    by_user: dict[int, list[tuple[str, int | None, int | None]]] = {}
    for r in rows:
        by_user.setdefault(r["user_id"], []).append(  # type: ignore[arg-type]
            (r["status"], r["range_start"], r["range_end"])  # type: ignore[arg-type]
        )
    result: dict[int, Progress] = {}
    for m in members:
        confirmed, pending = split_ranges(by_user.get(m["user_id"], []))  # type: ignore[arg-type]
        result[m["user_id"]] = progress(confirmed, pending, total)  # type: ignore[index]
    return result
