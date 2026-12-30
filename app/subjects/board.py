"""The task groups of the subject screen, built for one viewer."""

from dataclasses import dataclass
from datetime import date
from math import ceil

from app.core.db import Database
from app.subjects.access import SubjectAccess
from app.tasks import buckets
from app.tasks.buckets import Person, RowInfo, TaskView
from app.tasks.service import VISIBLE_ASSIGNMENT
from app.tasks.tags import Tag

PAGE_SIZE = 50


@dataclass(frozen=True)
class Board:
    """Groups to show (empty ones left out), the done rows of one page and paging."""

    groups: list[tuple[str, list[RowInfo]]]
    done: list[RowInfo]
    done_total: int
    page: int
    has_next: bool
    titles: dict[int, str]

    @property
    def open_count(self) -> int:
        return sum(len(rows) for _, rows in self.groups)


def parse_page(raw: str) -> int:
    return int(raw) if raw.isascii() and raw.isdigit() and 0 < int(raw) < 10**6 else 1


def _views(db: Database, access: SubjectAccess) -> tuple[list[TaskView], dict[int, str]]:
    viewer = int(access.user["id"])  # type: ignore[arg-type]
    rows = db.execute(
        "SELECT t.id AS task_id, t.title AS title, t.due_date AS due_date, a.user_id AS user_id,"
        " a.status AS status, u.name AS name,"
        " (SELECT MAX(r.created_at) FROM task_submissions s"
        "  JOIN task_reviews r ON r.submission_id = s.id"
        "  WHERE s.assignment_id = a.id) AS reviewed_at"
        " FROM tasks t"
        " LEFT JOIN task_assignments a ON a.task_id = t.id AND "
        + VISIBLE_ASSIGNMENT
        + " LEFT JOIN users u ON u.id = a.user_id"
        " WHERE t.subject_id = ? ORDER BY t.id, a.id",
        (access.subject["id"],),
    ).rows
    tasks: dict[int, dict[str, object]] = {}
    titles = {int(r["task_id"]): str(r["title"]) for r in rows}  # type: ignore[arg-type]
    for r in rows:
        task = tasks.setdefault(
            int(r["task_id"]),  # type: ignore[arg-type]
            {"due": r["due_date"], "mine": None, "others": [], "completed": ""},
        )
        if r["user_id"] is None:
            continue
        if r["user_id"] == viewer:
            task["mine"] = str(r["status"])
        else:
            task["others"].append(Person(str(r["name"]), str(r["status"])))  # type: ignore[attr-defined]
        if r["status"] == "approved" and r["reviewed_at"]:
            task["completed"] = max(str(task["completed"]), str(r["reviewed_at"]))
    can_review = not access.is_archived
    views = [
        TaskView(
            task_id,
            date.fromisoformat(str(t["due"])) if t["due"] else date.max,
            t["mine"],  # type: ignore[arg-type]
            tuple(t["others"]),  # type: ignore[arg-type]
            can_review,
            str(t["completed"]),
        )
        for task_id, t in tasks.items()
    ]
    return views, titles


def build_board(db: Database, access: SubjectAccess, today: date, page: int) -> Board:
    views, titles = _views(db, access)
    grouped = buckets.group_tasks(views, today)
    groups = [(b, grouped[b]) for b in buckets.BUCKETS if b != buckets.DONE and grouped[b]]
    done = grouped[buckets.DONE]
    page = min(page, max(1, ceil(len(done) / PAGE_SIZE)))
    start = (page - 1) * PAGE_SIZE
    return Board(
        groups,
        done[start : start + PAGE_SIZE],
        len(done),
        page,
        len(done) > start + PAGE_SIZE,
        titles,
    )


def row_tag(info: RowInfo) -> Tag:
    """The tag of a row; the to-review and missed groups count people instead."""
    if info.bucket == buckets.TO_REVIEW:
        return Tag("tag-blue", "check", "subjects.tag.waiting", {"count": info.waiting_count})
    if info.bucket == buckets.MISSED_BY_OTHERS:
        return Tag("tag-red", "alert", "subjects.tag.missed_by", {"count": info.missed_count})
    return info.tag
