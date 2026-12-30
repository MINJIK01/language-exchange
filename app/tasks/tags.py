from dataclasses import dataclass, field
from datetime import date

from app.core.i18n import Ref


@dataclass(frozen=True)
class Tag:
    css_class: str
    icon: str
    key: str
    params: dict[str, int | Ref] = field(default_factory=dict)


def late_days(due_date: date, submitted_on: date) -> int:
    """Days a submission came after its due date; 0 when on time."""
    return max((submitted_on - due_date).days, 0)


def due_phrase(due_date: date, today: date) -> tuple[str, dict[str, int | Ref]]:
    """Message key and parameters for the due wording: today, a weekday, or a date."""
    days = (due_date - today).days
    if days == 0:
        return "tasks.tag.due_today", {}
    if 0 < days < 7:
        return "tasks.tag.due_weekday", {"weekday": Ref(f"date.weekday.w{due_date.weekday()}")}
    return "tasks.tag.due_date", {
        "month": Ref(f"date.month.m{due_date.month}"),
        "day": due_date.day,
        "weekday": Ref(f"date.weekday_short.w{due_date.weekday()}"),
    }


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
    key, params = due_phrase(due_date, today)
    if days == 0:
        return Tag("tag-yellow", "clock", key, params)
    return Tag("tag-gray", "calendar", key, params)
