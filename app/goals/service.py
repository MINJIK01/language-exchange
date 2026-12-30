"""Final goals of a subject: validating, setting and changing them.

A subject has at most one current goal (ended_at IS NULL). Changing to a new goal keeps the old
row and fills its ended_at; fixing the current goal edits the row in place.
"""

from dataclasses import dataclass
from datetime import date

from app.auth.service import InvalidName, normalize_name
from app.core.clock import Clock
from app.core.db import Database, Statement, Value
from app.subjects.service import _EMOJI_PARTS

GOAL_TEXT_MAX_LENGTH = 80
TOTAL_MAX = 100_000
UNIT_MAX_LENGTH = 10


class GoalError(ValueError):
    """Base of goal validation errors; `key` is the message key shown to the user."""

    key = "goals.error.text"


class InvalidGoalText(GoalError):
    key = "goals.error.text"


class InvalidTargetDate(GoalError):
    key = "goals.error.date"


class InvalidTotal(GoalError):
    key = "goals.error.total"


class InvalidUnit(GoalError):
    key = "goals.error.unit"


class UnitRequired(GoalError):
    key = "goals.error.unit_required"


class TotalRequired(GoalError):
    key = "goals.error.total_required"


class UnitLocked(GoalError):
    key = "goals.error.unit_locked"


class TotalBelowUsed(GoalError):
    key = "goals.error.total_below_used"


@dataclass(frozen=True)
class GoalInput:
    text: str
    target_date: str | None = None
    total: int | None = None
    unit: str | None = None


def blank(text: str, target_date: str, total: str, unit: str) -> bool:
    """True when nothing was entered, so no goal is meant."""
    return not any(v.strip() for v in (text, target_date, total, unit))


def validate_goal(text: str, target_date: str, total: str, unit: str) -> GoalInput:
    """Check the raw form values; raise a GoalError for the first problem."""
    try:
        clean_text = normalize_name(text, GOAL_TEXT_MAX_LENGTH, _EMOJI_PARTS)
    except InvalidName:
        raise InvalidGoalText(text) from None

    raw_date = target_date.strip()
    clean_date = None
    if raw_date:
        try:
            clean_date = date.fromisoformat(raw_date).isoformat()
        except ValueError:
            raise InvalidTargetDate(target_date) from None
        if clean_date != raw_date:
            raise InvalidTargetDate(target_date)

    raw_total = total.strip()
    clean_total = None
    if raw_total:
        if not (raw_total.isascii() and raw_total.isdigit()):
            raise InvalidTotal(total)
        clean_total = int(raw_total)
        if not 1 <= clean_total <= TOTAL_MAX:
            raise InvalidTotal(total)

    clean_unit = None
    if clean_total is None and unit.strip():
        raise TotalRequired(total)
    if clean_total is not None:
        if not unit.strip():
            raise UnitRequired(unit)
        try:
            clean_unit = normalize_name(unit, UNIT_MAX_LENGTH)
        except InvalidName:
            raise InvalidUnit(unit) from None
    return GoalInput(clean_text, clean_date, clean_total, clean_unit)


def insert_statement(
    clock: Clock, user_id: int, goal: GoalInput, subject_id: Value | None = None
) -> Statement:
    """INSERT of a goal; with no subject_id it targets the subject of the last inserted member row.

    The latter is for `create_subject`, where the subject id is not known before the batch runs.
    """
    if subject_id is None:
        subject_sql = "(SELECT subject_id FROM subject_members WHERE id = last_insert_rowid())"
        subject_params: tuple[Value, ...] = ()
    else:
        subject_sql = "?"
        subject_params = (subject_id,)
    return (
        "INSERT INTO subject_goals (subject_id, text, target_date, total, unit, created_by,"
        f" created_at) VALUES ({subject_sql}, ?, ?, ?, ?, ?, ?)",
        (
            *subject_params,
            goal.text,
            goal.target_date,
            goal.total,
            goal.unit,
            user_id,
            clock.now().isoformat(),
        ),
    )


def current_goal(db: Database, subject_id: int) -> dict[str, Value] | None:
    rows = db.execute(
        "SELECT * FROM subject_goals WHERE subject_id = ? AND ended_at IS NULL", (subject_id,)
    ).rows
    return rows[0] if rows else None


def past_goals(db: Database, subject_id: int) -> list[dict[str, Value]]:
    """Ended goals, the most recently ended first."""
    return db.execute(
        "SELECT * FROM subject_goals WHERE subject_id = ? AND ended_at IS NOT NULL"
        " ORDER BY ended_at DESC, id DESC",
        (subject_id,),
    ).rows


def max_used_end(db: Database, goal_id: int) -> int | None:
    """The largest range_end among the goal's tasks, or None if none has a range."""
    rows = db.execute(
        "SELECT MAX(range_end) AS used FROM tasks WHERE goal_id = ? AND range_end IS NOT NULL",
        (goal_id,),
    ).rows
    return rows[0]["used"] if rows else None  # type: ignore[return-value]


def replace_goal(
    db: Database, clock: Clock, user_id: int, subject_id: int, goal: GoalInput
) -> None:
    """Switch to a new goal; the current one stays as a past goal."""
    now = clock.now().isoformat()
    db.batch(
        [
            (
                "UPDATE subject_goals SET ended_at = ? WHERE subject_id = ? AND ended_at IS NULL",
                (now, subject_id),
            ),
            insert_statement(clock, user_id, goal, subject_id),
        ]
    )


def edit_goal(db: Database, clock: Clock, user_id: int, subject_id: int, goal: GoalInput) -> None:
    """Fix the current goal in place; with no current goal this sets the first one.

    Once tasks have ranges the unit is fixed and the total cannot drop below the largest end.
    """
    current = current_goal(db, subject_id)
    if current is None:
        replace_goal(db, clock, user_id, subject_id, goal)
        return
    used = max_used_end(db, int(current["id"]))  # type: ignore[arg-type]
    if used is not None:
        if goal.unit != current["unit"]:
            raise UnitLocked(goal.unit)
        if goal.total is None or goal.total < used:
            raise TotalBelowUsed(goal.total)
    db.execute(
        "UPDATE subject_goals SET text = ?, target_date = ?, total = ?, unit = ?"
        " WHERE id = ? AND ended_at IS NULL",
        (goal.text, goal.target_date, goal.total, goal.unit, current["id"]),
    )
