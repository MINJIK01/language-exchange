"""The part of a goal's total amount a task covers, e.g. pages 125 to 148."""

from app.core.db import Database, Value
from app.goals.service import current_goal, max_used_end


class InvalidRange(ValueError):
    """Start or end is not a whole number, is outside 1..total, or end is before start."""


class RangeLocked(Exception):
    """Somebody already submitted work, so the range stays."""


def parse_number(raw: str | None) -> int | None:
    """Blank (or missing) is None; raise InvalidRange for anything but plain digits."""
    text = (raw or "").strip()
    if not text:
        return None
    if not (text.isascii() and text.isdigit()) or len(text) > 9:
        raise InvalidRange(raw)
    return int(text)


def next_start(db: Database, goal_id: int) -> int:
    """One after the furthest end among the goal's tasks, or 1 when none has a range."""
    used = max_used_end(db, goal_id)
    return 1 if used is None else int(used) + 1


def check_range(start: int | None, end: int | None, total: int) -> tuple[int, int] | None:
    """None for no range (both blank); otherwise a valid (start, end) within 1..total."""
    if start is None and end is None:
        return None
    if start is None or end is None or not 1 <= start <= end <= total:
        raise InvalidRange((start, end))
    return start, end


def resolve_new(
    db: Database, subject_id: int, start: int | None, end: int | None
) -> tuple[int | None, int | None, int | None]:
    """(goal_id, range_start, range_end) for a task being created in the subject."""
    goal = current_goal(db, subject_id)
    if goal is None:
        return None, None, None
    goal_id = int(goal["id"])  # type: ignore[arg-type]
    if goal["total"] is None:
        return goal_id, None, None
    if end is None:
        if start is not None:
            raise InvalidRange(start)
        return goal_id, None, None
    first = next_start(db, goal_id) if start is None else start
    checked = check_range(first, end, int(goal["total"]))  # type: ignore[arg-type]
    assert checked is not None
    return goal_id, checked[0], checked[1]


def suggested_start(db: Database, subject_id: int) -> tuple[dict[str, Value], int] | None:
    """The current goal with a total and the start a new task would get, or None."""
    goal = current_goal(db, subject_id)
    if goal is None or goal["total"] is None:
        return None
    return goal, next_start(db, int(goal["id"]))  # type: ignore[arg-type]
