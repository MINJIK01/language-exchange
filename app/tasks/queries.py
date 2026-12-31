"""Every task the viewer sees in the subjects they take part in, for the list screens.

One query returns the tasks with all visible assignments; the groups come from
`app.tasks.buckets` so the today, all-tasks and my-subjects screens agree.
"""

from dataclasses import dataclass
from datetime import date

from app.core.db import Database
from app.tasks.buckets import Person, RowInfo, TaskView, describe
from app.tasks.nudges import NUDGER_SQL
from app.tasks.recurrence_dates import parse_weekdays
from app.tasks.service import VISIBLE_ASSIGNMENT


@dataclass(frozen=True)
class Item:
    """A task with the subject it belongs to and how the viewer sees it."""

    subject_id: int
    subject_name: str
    title: str
    info: RowInfo
    repeat_days: tuple[int, ...] = ()
    comments: int = 0
    nudger: str = ""

    @property
    def task_id(self) -> int:
        return self.info.view.task_id  # type: ignore[union-attr]


def load_items(db: Database, user_id: int, today: date) -> list[Item]:
    """Tasks of the viewer's active subjects that have at least one visible assignment.

    A single query whatever the number of subjects. The viewer may confirm other
    people's work in any subject they take part in.
    """
    rows = db.execute(
        "SELECT t.id AS task_id, t.subject_id AS subject_id, t.title AS title,"
        " t.due_date AS due_date, s.name AS subject_name, a.user_id AS user_id,"
        " a.status AS status, u.name AS user_name, rc.weekdays AS weekdays,"
        " CASE WHEN a.user_id = ? THEN " + NUDGER_SQL + " END AS nudger,"
        " (SELECT COUNT(*) FROM task_comments c WHERE c.task_id = t.id) AS comment_count,"
        " (SELECT MAX(r.created_at) FROM task_reviews r"
        " JOIN task_submissions ss ON ss.id = r.submission_id"
        " WHERE ss.assignment_id = a.id AND r.result = 'approved') AS completed_at"
        " FROM tasks t JOIN subjects s ON s.id = t.subject_id"
        " JOIN subject_members me ON me.subject_id = s.id AND me.user_id = ?"
        " AND me.left_at IS NULL"
        " JOIN task_assignments a ON a.task_id = t.id AND "
        + VISIBLE_ASSIGNMENT
        + " JOIN users u ON u.id = a.user_id"
        " LEFT JOIN task_recurrences rc ON rc.id = t.recurrence_id"
        " WHERE s.archived_at IS NULL AND t.due_date IS NOT NULL"
        " ORDER BY t.id, a.id",
        (user_id, user_id),
    ).rows
    tasks: dict[int, list[dict]] = {}
    for r in rows:
        tasks.setdefault(int(r["task_id"]), []).append(r)  # type: ignore[arg-type]
    items = []
    for group in tasks.values():
        first = group[0]
        mine = next((r for r in group if r["user_id"] == user_id), None)
        others = tuple(
            Person(str(r["user_name"]), str(r["status"])) for r in group if r is not mine
        )
        completed = max((str(r["completed_at"] or "") for r in group), default="")
        view = TaskView(
            int(first["task_id"]),
            date.fromisoformat(str(first["due_date"])),
            None if mine is None else str(mine["status"]),
            others,
            can_review=True,
            completed_at=completed,
        )
        items.append(
            Item(
                int(first["subject_id"]),
                str(first["subject_name"]),
                str(first["title"]),
                describe(view, today),
                tuple(sorted(parse_weekdays(str(first["weekdays"])))) if first["weekdays"] else (),
                int(first["comment_count"]),  # type: ignore[arg-type]
                str(mine["nudger"] or "") if mine else "",
            )
        )
    return items
