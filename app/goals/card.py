"""What the goal card on the subject screen shows: the goal and each person's progress."""

from dataclasses import dataclass
from datetime import date

from app.core.db import Database, Value
from app.goals import achievements, service
from app.goals.progress import Progress, daily_amount
from app.goals.queries import member_progress

NAMES_SHOWN = 3


@dataclass(frozen=True)
class GoalCard:
    goal: dict[str, Value]
    days_left: int | None  # None without a date; negative once the date has passed
    overdue: bool
    unit: str
    mine: Progress | None
    per_day: int | None  # learner's amount per day
    per_day_percent: int | None  # for teachers: the share of the whole goal per day
    others: list[tuple[str, int]]  # (name, percent) for teachers, the first few
    others_more: int
    achieved: int
    learner_total: int
    my_status: str | None  # achievement status of a learner viewer
    can_achieve: bool


def build_card(
    db: Database,
    subject_id: int,
    viewer_id: int,
    viewer_role: str,
    names: dict[int, str],
    today: date,
    archived: bool,
) -> GoalCard | None:
    goal = service.current_goal(db, subject_id)
    if goal is None:
        return None
    goal_id = int(goal["id"])  # type: ignore[arg-type]
    total = int(goal["total"] or 0)  # type: ignore[arg-type]
    target = date.fromisoformat(str(goal["target_date"])) if goal["target_date"] else None
    days_left = (target - today).days if target else None
    overdue = days_left is not None and days_left < 0
    learner = viewer_role == "learner"
    everyone = member_progress(db, subject_id) if total else {}
    mine = everyone.get(viewer_id) if learner else None
    per_day = None
    if mine is not None and target is not None:
        amount = daily_amount(total - mine.done, target, today)
        per_day = amount.amount if amount.status == "per_day" else None
    per_day_percent = None
    if not learner and days_left is not None and not overdue:
        per_day_percent = min(100, -(-100 // (days_left + 1)))
    ranked = [] if learner else [(names[uid], p.percent) for uid, p in everyone.items()]
    summary = achievements.summary(db, subject_id, goal_id)
    status = achievements.my_status(db, goal_id, viewer_id) if learner else None
    return GoalCard(
        goal=goal,
        days_left=days_left,
        overdue=overdue,
        unit=str(goal["unit"] or ""),
        mine=mine,
        per_day=per_day,
        per_day_percent=per_day_percent,
        others=ranked[:NAMES_SHOWN],
        others_more=max(0, len(ranked) - NAMES_SHOWN),
        achieved=summary.achieved,
        learner_total=summary.total,
        my_status=status,
        can_achieve=learner and not archived and status in ("todo", "redo", "submitted"),
    )
