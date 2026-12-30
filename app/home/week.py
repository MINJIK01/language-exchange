"""'This week' progress on the today screen: submitted or confirmed out of due this week."""

from dataclasses import dataclass
from datetime import date, timedelta

from app.core.clock import Clock, local_today
from app.core.db import Database

WINDOW_DAYS = 8
DONE_STATUSES = ("submitted", "approved")


@dataclass(frozen=True)
class WeekCount:
    """One person's tasks due in their own Monday-to-Sunday week."""

    name: str
    is_me: bool
    done: int
    total: int

    @property
    def percent(self) -> int:
        return self.done * 100 // self.total if self.total else 0


def week_bounds(today: date) -> tuple[date, date]:
    monday = today - timedelta(days=today.weekday())
    return monday, monday + timedelta(days=6)


def week_counts(db: Database, clock: Clock, viewer_id: int) -> list[WeekCount]:
    """The viewer first, then the people sharing an active subject with them by name.

    Only learners still in the subject, and only tasks of the viewer's unarchived
    subjects, count. Each person's week comes from their own time zone;
    people with nothing due that week are left out and
    assignments sent back to redo count in the total only.
    """
    # Wide enough for any time zone's week; the exact Monday-to-Sunday is decided below.
    utc_day = clock.now().date()
    margin = timedelta(days=WINDOW_DAYS)
    rows = db.execute(
        "SELECT a.user_id AS user_id, u.name AS name, u.timezone AS timezone,"
        " a.status AS status, t.due_date AS due_date"
        " FROM tasks t JOIN subjects s ON s.id = t.subject_id"
        " JOIN subject_members me ON me.subject_id = s.id AND me.user_id = ?"
        " AND me.left_at IS NULL"
        " JOIN task_assignments a ON a.task_id = t.id"
        " JOIN subject_members am ON am.subject_id = s.id AND am.user_id = a.user_id"
        " AND am.role = 'learner' AND am.left_at IS NULL"
        " JOIN users u ON u.id = a.user_id"
        " WHERE s.archived_at IS NULL AND t.due_date BETWEEN ? AND ?",
        (viewer_id, (utc_day - margin).isoformat(), (utc_day + margin).isoformat()),
    ).rows
    bounds: dict[str, tuple[str, str]] = {}
    people: dict[int, list] = {}
    for r in rows:
        tz = str(r["timezone"])
        if tz not in bounds:
            first, last = week_bounds(local_today(clock, tz))
            bounds[tz] = (first.isoformat(), last.isoformat())
        first_day, last_day = bounds[tz]
        if not first_day <= str(r["due_date"]) <= last_day:
            continue
        entry = people.setdefault(int(r["user_id"]), [str(r["name"]), 0, 0])  # type: ignore[arg-type]
        entry[2] += 1
        if r["status"] in DONE_STATUSES:
            entry[1] += 1
    counts = [WeekCount(n, uid == viewer_id, d, tot) for uid, (n, d, tot) in people.items()]
    return sorted(counts, key=lambda c: (not c.is_me, c.name))
