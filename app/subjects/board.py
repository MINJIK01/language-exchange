"""The task groups of the subject screen, built for one viewer."""

from dataclasses import dataclass, field
from datetime import date, timedelta
from math import ceil

from app.core.db import Database
from app.subjects.access import SubjectAccess
from app.tasks import buckets
from app.tasks.buckets import Person, RowInfo, TaskView
from app.tasks.nudges import nudged_by
from app.tasks.recurrence_dates import parse_weekdays
from app.tasks.service import VISIBLE_ASSIGNMENT
from app.tasks.tags import Tag

PAGE_SIZE = 50
AHEAD_DAYS = 6
RECENT_DONE = 10


@dataclass(frozen=True)
class Board:
    """Groups to show (empty ones left out), the done rows of one page and paging."""

    groups: list[tuple[str, list[RowInfo]]]
    done: list[RowInfo]
    done_total: int
    page: int
    has_next: bool
    titles: dict[int, str]
    repeats: dict[int, tuple[int, ...]]
    comments: dict[int, int]
    expanded: bool = False
    has_more: bool = False
    open_count: int = 0
    nudges: dict[int, str] = field(default_factory=dict)


def parse_page(raw: str) -> int:
    return int(raw) if raw.isascii() and raw.isdigit() and 0 < int(raw) < 10**6 else 1


def _views(
    db: Database, access: SubjectAccess
) -> tuple[
    list[TaskView], dict[int, str], dict[int, tuple[int, ...]], dict[int, int], dict[int, int]
]:
    viewer = int(access.user["id"])  # type: ignore[arg-type]
    rows = db.execute(
        "SELECT t.id AS task_id, t.title AS title, t.due_date AS due_date, a.user_id AS user_id,"
        " a.status AS status, u.name AS name, rc.weekdays AS weekdays,"
        " t.recurrence_id AS recurrence_id,"
        " (SELECT COUNT(*) FROM task_comments c WHERE c.task_id = t.id) AS comment_count,"
        " (SELECT MAX(r.created_at) FROM task_submissions s"
        "  JOIN task_reviews r ON r.submission_id = s.id"
        "  WHERE s.assignment_id = a.id) AS reviewed_at"
        " FROM tasks t"
        " LEFT JOIN task_assignments a ON a.task_id = t.id AND "
        + VISIBLE_ASSIGNMENT
        + " LEFT JOIN users u ON u.id = a.user_id"
        " LEFT JOIN task_recurrences rc ON rc.id = t.recurrence_id"
        " WHERE t.subject_id = ? ORDER BY t.id, a.id",
        (access.subject["id"],),
    ).rows
    tasks: dict[int, dict[str, object]] = {}
    titles = {int(r["task_id"]): str(r["title"]) for r in rows}  # type: ignore[arg-type]
    repeats = {
        int(r["task_id"]): tuple(sorted(parse_weekdays(str(r["weekdays"]))))  # type: ignore[arg-type]
        for r in rows
        if r["weekdays"]
    }
    counts = {int(r["task_id"]): int(r["comment_count"]) for r in rows}  # type: ignore[arg-type]
    series = {
        int(r["task_id"]): int(r["recurrence_id"])  # type: ignore[arg-type]
        for r in rows
        if r["recurrence_id"] is not None
    }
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
    return views, titles, repeats, counts, series


def _keep_nearest_repeat(grouped: dict[str, list[RowInfo]], series: dict[int, int]) -> None:
    """Of one repeat's tasks not yet due, keep only the nearest across this week and later.

    Tasks in the other groups (now, to review, missed, waiting) all stay.
    """
    seen: set[int] = set()
    for b in (buckets.THIS_WEEK, buckets.LATER):
        kept = []
        for info in grouped[b]:
            rid = series.get(info.view.task_id)  # type: ignore[union-attr]
            if rid is not None:
                if rid in seen:
                    continue
                seen.add(rid)
            kept.append(info)
        grouped[b] = kept


def build_board(
    db: Database, access: SubjectAccess, today: date, page: int, more: bool = False
) -> Board:
    """By default open tasks due within 6 days of `today` and the 10 latest finished ones.

    `more` (or a page after the first) shows everything.
    """
    views, titles, repeats, counts, series = _views(db, access)
    grouped = buckets.group_tasks(views, today)
    nudges = nudged_by(db, int(access.user["id"]), int(access.subject["id"]))  # type: ignore[arg-type]
    expanded = more or page > 1
    last = today + timedelta(days=AHEAD_DAYS)
    groups = []
    hidden = 0
    _keep_nearest_repeat(grouped, series)
    open_count = sum(len(grouped[b]) for b in buckets.BUCKETS if b != buckets.DONE)
    for b in buckets.BUCKETS:
        if b == buckets.DONE:
            continue
        rows = grouped[b]
        if not expanded:
            shown = [r for r in rows if r.view.due_date <= last]  # type: ignore[union-attr]
            hidden += len(rows) - len(shown)
            rows = shown
        if rows:
            groups.append((b, rows))
    done = grouped[buckets.DONE]
    if not expanded:
        return Board(
            groups,
            done[:RECENT_DONE],
            len(done),
            1,
            False,
            titles,
            repeats,
            counts,
            False,
            bool(hidden) or len(done) > RECENT_DONE,
            open_count,
            nudges,
        )
    page = min(page, max(1, ceil(len(done) / PAGE_SIZE)))
    start = (page - 1) * PAGE_SIZE
    return Board(
        groups,
        done[start : start + PAGE_SIZE],
        len(done),
        page,
        len(done) > start + PAGE_SIZE,
        titles,
        repeats,
        counts,
        True,
        open_count=open_count,
        nudges=nudges,
    )


def row_tag(info: RowInfo) -> Tag:
    """The tag of a row; the to-review and missed groups count people instead."""
    if info.bucket == buckets.TO_REVIEW:
        return Tag("tag-blue", "check", "subjects.tag.waiting", {"count": info.waiting_count})
    if info.bucket == buckets.MISSED_BY_OTHERS:
        return Tag("tag-red", "alert", "subjects.tag.missed_by", {"count": info.missed_count})
    return info.tag
