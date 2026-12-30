"""Which group a task belongs to for a viewer, and the values its row needs.

Pure functions: no DB, no clock. The caller passes the viewer's local `today`.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from app.tasks.tags import Tag, compute_tag

NOW = "now"
TO_REVIEW = "to_review"
MISSED_BY_OTHERS = "missed_by_others"
THIS_WEEK = "this_week"
LATER = "later"
WAITING = "waiting"
DONE = "done"

# Top to bottom: a task goes into the first group it fits.
BUCKETS = (NOW, TO_REVIEW, MISSED_BY_OTHERS, THIS_WEEK, LATER, WAITING, DONE)

MAX_NAMES = 2
MISSED_DAYS = 7
_UNFINISHED = ("todo", "redo")


@dataclass(frozen=True)
class Person:
    """Someone else's assignment on the task."""

    name: str
    status: str


@dataclass(frozen=True)
class TaskView:
    """A task as one viewer sees it.

    `mine` is the viewer's own status, or None without an assignment of their own
    (a student who joined later, a teacher). `others` are the other people's
    assignments. `can_review` is whether the viewer confirms other people's work.
    `completed_at` orders the done group (UTC ISO string, compared
    as text, latest first; an empty string, e.g. for a stale task, sorts last).
    """

    task_id: int
    due_date: date
    mine: str | None
    others: tuple[Person, ...] = ()
    can_review: bool = False
    completed_at: str = ""


@dataclass(frozen=True)
class RowInfo:
    bucket: str
    tag: Tag
    total: int = 0
    submitted_count: int = 0
    waiting_count: int = 0
    missed_count: int = 0
    waiting_names: tuple[str, ...] = ()
    waiting_more: int = 0
    view: TaskView | None = field(default=None, compare=False)


def week_end(today: date) -> date:
    """The Sunday that ends the week containing `today` (weeks run Monday to Sunday)."""
    return today + timedelta(days=6 - today.weekday())


def _submitted_others(task: TaskView) -> list[Person]:
    return [p for p in task.others if p.status == "submitted"]


def _missed_others(task: TaskView, today: date) -> list[Person]:
    if not today - timedelta(days=MISSED_DAYS) <= task.due_date < today:
        return []
    return [p for p in task.others if p.status in _UNFINISHED]


def _all_finished(task: TaskView) -> bool:
    statuses = [p.status for p in task.others]
    if task.mine is not None:
        statuses.append(task.mine)
    return bool(statuses) and all(s == "approved" for s in statuses)


def bucket_of(task: TaskView, today: date) -> str:
    """The first group the task fits for a viewer whose local date is `today`."""
    mine = task.mine
    recent = task.due_date >= today - timedelta(days=MISSED_DAYS)
    if mine == "redo" or (recent and mine == "todo" and task.due_date <= today):
        return NOW
    if task.can_review and _submitted_others(task):
        return TO_REVIEW
    if mine is None and _missed_others(task, today):
        return MISSED_BY_OTHERS
    if mine == "approved" or _all_finished(task):
        return DONE
    if mine == "submitted":
        return WAITING
    # Past due and still open (older than the 7-day window, or nothing for the viewer
    # to act on) goes to the done group, tagged as missed. A task with no assignments
    # at all also ends up there.
    if task.due_date < today:
        return DONE
    if any(p.status in _UNFINISHED or p.status == "submitted" for p in task.others) or (
        mine == "todo"
    ):
        return THIS_WEEK if task.due_date <= week_end(today) else LATER
    return DONE


def _names(people: list[Person]) -> tuple[tuple[str, ...], int]:
    names = tuple(p.name for p in people[:MAX_NAMES])
    return names, max(len(people) - MAX_NAMES, 0)


def describe(task: TaskView, today: date) -> RowInfo:
    """The group, tag and second-line values of a task row.

    `total` is the number of assignments and `submitted_count` how many of them are
    submitted or approved (the "1 of 3 submitted" line), in every group. In the to-review
    group `waiting_count` is the people whose submissions wait for the viewer; in the
    missed group `missed_count` is the people who missed the due date. `waiting_names`
    (at most two, then `waiting_more`) names those people.

    The screen's "N명 기다림" and "N명 놓침" tags need a count parameter; the tag keys
    returned here have none yet, so the screen task adds them to ko/zh/en.
    """
    bucket = bucket_of(task, today)
    statuses = [p.status for p in task.others]
    if task.mine is not None:
        statuses.append(task.mine)
    total = len(statuses)
    submitted_count = sum(s in ("submitted", "approved") for s in statuses)
    waiting_count = missed_count = 0
    names: tuple[str, ...] = ()
    more = 0
    if bucket == TO_REVIEW:
        waiting = _submitted_others(task)
        waiting_count = len(waiting)
        names, more = _names(waiting)
    elif bucket == MISSED_BY_OTHERS:
        missed = _missed_others(task, today)
        missed_count = len(missed)
        names, more = _names(missed)
    if task.mine is not None:
        tag = compute_tag(task.mine, task.due_date, today)
    elif bucket == TO_REVIEW:
        tag = compute_tag("submitted", task.due_date, today)
    elif bucket == DONE and _all_finished(task):
        tag = compute_tag("approved", task.due_date, today)
    elif bucket == DONE and task.others and not any(p.status in _UNFINISHED for p in task.others):
        tag = compute_tag("submitted", task.due_date, today)
    else:
        # Someone without an assignment of their own (a teacher) still sees the due tag.
        tag = compute_tag("todo", task.due_date, today)
    return RowInfo(
        bucket, tag, total, submitted_count, waiting_count, missed_count, names, more, task
    )


def group_tasks(tasks: list[TaskView], today: date) -> dict[str, list[RowInfo]]:
    """Every group (empty ones too) with its rows sorted: earliest due first, done latest first."""
    groups: dict[str, list[RowInfo]] = {b: [] for b in BUCKETS}
    for task in tasks:
        info = describe(task, today)
        groups[info.bucket].append(info)
    for name, rows in groups.items():
        if name == DONE:
            rows.sort(key=lambda r: (r.view.completed_at, r.view.task_id), reverse=True)  # type: ignore[union-attr]
        else:
            rows.sort(key=lambda r: (r.view.due_date, r.view.task_id))  # type: ignore[union-attr]
    return groups
