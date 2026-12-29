from dataclasses import dataclass, field
from datetime import date

WEEKDAY_KEYS = tuple(f"tasks.tag.due_weekday_{i}" for i in range(7))


@dataclass(frozen=True)
class Tag:
    css_class: str
    icon: str
    key: str
    params: dict[str, int] = field(default_factory=dict)


def late_days(due_date: date, submitted_on: date) -> int:
    """Days a submission came after its due date; 0 when on time."""
    return max((submitted_on - due_date).days, 0)


def compute_tag(status: str, due_date: date, today: date, *, mine: bool = True) -> Tag:
    """The tag for a task as seen by someone whose local date is `today`.

    `mine` is whether the viewer is the assignee.
    """
    if status == "redo":
        return Tag("tag-yellow", "redo", "tasks.tag.redo")
    if status == "submitted":
        return Tag("tag-blue", "check", "tasks.tag.submitted")
    if status == "approved":
        return Tag("tag-green", "check", "tasks.tag.approved")
    if status != "todo":
        raise ValueError(f"unknown task status: {status}")

    days = (due_date - today).days
    if days < 0:
        return Tag("tag-red", "alert", "tasks.tag.missed")
    if not mine:
        return Tag("tag-gray", "clock", "tasks.tag.not_submitted")
    if days == 0:
        return Tag("tag-yellow", "clock", "tasks.tag.due_today")
    if days <= 7:
        return Tag("tag-gray", "calendar", WEEKDAY_KEYS[due_date.weekday()])
    return Tag(
        "tag-gray", "calendar", "tasks.tag.due_date", {"month": due_date.month, "day": due_date.day}
    )
