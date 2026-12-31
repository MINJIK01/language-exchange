"""Nudging someone to do a task: who may, and at most two a day per recipient and subject."""

from dataclasses import dataclass
from enum import Enum

from app.core.clock import Clock, local_today
from app.core.db import Database
from app.push.notify import checker_ids
from app.tasks.service import VISIBLE_ASSIGNMENT

DAILY_LIMIT = 2
NUDGEABLE = ("todo", "redo")


class NudgeResult(Enum):
    SENT = "sent"
    LIMIT = "limit"
    ALREADY_SUBMITTED = "already_submitted"
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class Nudge:
    result: NudgeResult
    id: int | None = None


def _active_subject(db: Database, subject_id: int) -> dict[str, object] | None:
    rows = db.execute(
        "SELECT id, kind FROM subjects WHERE id = ? AND archived_at IS NULL", (subject_id,)
    ).rows
    return rows[0] if rows else None


def nudgeable_user_ids(db: Database, sender_id: int, subject_id: int, task_id: int) -> set[int]:
    """The people the sender may nudge about this task right now (no daily limit applied)."""
    subject = _active_subject(db, subject_id)
    if subject is None or sender_id not in checker_ids(db, subject_id, str(subject["kind"])):
        return set()
    rows = db.execute(
        "SELECT a.user_id FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        " JOIN subject_members m ON m.subject_id = t.subject_id AND m.user_id = a.user_id"
        " AND m.left_at IS NULL"
        f" WHERE t.id = ? AND t.subject_id = ? AND a.user_id != ? AND {VISIBLE_ASSIGNMENT}"
        f" AND a.status IN ({', '.join('?' * len(NUDGEABLE))})",
        (task_id, subject_id, sender_id, *NUDGEABLE),
    ).rows
    return {int(r["user_id"]) for r in rows}  # type: ignore[arg-type]


def nudged_today(
    db: Database, clock: Clock, subject_id: int, recipient_ids: set[int]
) -> dict[int, int]:
    """How many nudges each recipient got today (their own day) in this subject."""
    if not recipient_ids:
        return {}
    marks = ", ".join("?" * len(recipient_ids))
    ids = tuple(sorted(recipient_ids))
    zones = {
        int(r["id"]): str(r["timezone"])  # type: ignore[arg-type]
        for r in db.execute(f"SELECT id, timezone FROM users WHERE id IN ({marks})", ids).rows
    }
    counts = {
        (int(r["recipient_id"]), str(r["local_date"])): int(r["n"])  # type: ignore[arg-type]
        for r in db.execute(
            "SELECT recipient_id, local_date, COUNT(*) AS n FROM task_nudges"
            f" WHERE subject_id = ? AND recipient_id IN ({marks})"
            " GROUP BY recipient_id, local_date",
            (subject_id, *ids),
        ).rows
    }
    return {
        uid: counts.get((uid, local_today(clock, tz).isoformat()), 0) for uid, tz in zones.items()
    }


def nudge(
    db: Database,
    clock: Clock,
    sender_id: int,
    subject_id: int,
    task_id: int,
    recipient_id: int,
) -> Nudge:
    """Record a nudge in one statement that also checks the rules and the daily limit.

    The count is of the recipient's day (their timezone) in this subject, over all tasks and
    senders, and the rows outlive their tasks, so deleting a task gives nothing back.
    """
    users = db.execute("SELECT timezone FROM users WHERE id = ?", (recipient_id,)).rows
    if not users:
        return Nudge(NudgeResult.NOT_FOUND)
    day = local_today(clock, str(users[0]["timezone"])).isoformat()
    # The sender condition (the EXISTS below) is the same rule as notify.checker_ids: change both.
    rows = db.execute(
        "INSERT INTO task_nudges"
        " (subject_id, task_id, sender_id, recipient_id, local_date, created_at)"
        " SELECT t.subject_id, t.id, ?, a.user_id, ?, ?"
        " FROM tasks t JOIN subjects s ON s.id = t.subject_id"
        " JOIN task_assignments a ON a.task_id = t.id AND a.user_id = ?"
        " JOIN subject_members rm ON rm.subject_id = t.subject_id AND rm.user_id = a.user_id"
        " AND rm.left_at IS NULL"
        " WHERE t.id = ? AND t.subject_id = ? AND s.archived_at IS NULL AND a.user_id != ?"
        f" AND {VISIBLE_ASSIGNMENT}"
        f" AND a.status IN ({', '.join('?' * len(NUDGEABLE))})"
        " AND EXISTS (SELECT 1 FROM subject_members sm WHERE sm.subject_id = t.subject_id"
        " AND sm.user_id = ? AND sm.left_at IS NULL AND ("
        "(s.kind != 'together' AND sm.role = 'helper')"
        " OR ((s.kind = 'together' OR NOT EXISTS (SELECT 1 FROM subject_members h"
        " WHERE h.subject_id = t.subject_id AND h.role = 'helper' AND h.left_at IS NULL))"
        ")))"
        " AND (SELECT COUNT(*) FROM task_nudges n WHERE n.recipient_id = a.user_id"
        " AND n.subject_id = t.subject_id AND n.local_date = ?) < ?"
        " RETURNING id",
        (
            sender_id,
            day,
            clock.now().isoformat(),
            recipient_id,
            task_id,
            subject_id,
            sender_id,
            *NUDGEABLE,
            sender_id,
            day,
            DAILY_LIMIT,
        ),
    ).rows
    if rows:
        return Nudge(NudgeResult.SENT, int(rows[0]["id"]))  # type: ignore[arg-type]
    return Nudge(_why_not(db, sender_id, subject_id, task_id, recipient_id, day))


def _why_not(
    db: Database, sender_id: int, subject_id: int, task_id: int, recipient_id: int, day: str
) -> NudgeResult:
    """Tell a full day and a finished task apart from a request that must be a 404."""
    subject = _active_subject(db, subject_id)
    if subject is None or recipient_id == sender_id:
        return NudgeResult.NOT_FOUND
    if sender_id not in checker_ids(db, subject_id, str(subject["kind"])):
        return NudgeResult.NOT_FOUND
    rows = db.execute(
        "SELECT a.status FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        " JOIN subject_members m ON m.subject_id = t.subject_id AND m.user_id = a.user_id"
        " AND m.left_at IS NULL"
        f" WHERE t.id = ? AND t.subject_id = ? AND a.user_id = ? AND {VISIBLE_ASSIGNMENT}",
        (task_id, subject_id, recipient_id),
    ).rows
    if not rows:
        return NudgeResult.NOT_FOUND
    if rows[0]["status"] not in NUDGEABLE:
        return NudgeResult.ALREADY_SUBMITTED
    return NudgeResult.LIMIT


# The name of whoever nudged the assignment `a` last, while it is open (to do or redo) and the
# nudge is newer than its last submission; empty when there is none. The name stays even after
# the sender left the subject.
NUDGER_SQL = (
    "(SELECT nu.name FROM task_nudges n JOIN users nu ON nu.id = n.sender_id"
    " WHERE n.task_id = a.task_id AND n.recipient_id = a.user_id"
    f" AND a.status IN ({', '.join(repr(s) for s in NUDGEABLE)})"
    " AND n.created_at > COALESCE((SELECT MAX(ns.created_at) FROM task_submissions ns"
    " WHERE ns.assignment_id = a.id), '')"
    " ORDER BY n.created_at DESC, n.id DESC LIMIT 1)"
)


def nudged_by(
    db: Database, recipient_id: int, subject_id: int | None = None, task_id: int | None = None
) -> dict[int, str]:
    """Task id to the name of whoever nudged the recipient last, in one query."""
    rows = db.execute(
        f"SELECT a.task_id AS task_id, {NUDGER_SQL} AS name FROM task_assignments a"
        " JOIN tasks t ON t.id = a.task_id"
        " WHERE a.user_id = ? AND (? IS NULL OR t.subject_id = ?) AND (? IS NULL OR t.id = ?)",
        (recipient_id, subject_id, subject_id, task_id, task_id),
    ).rows
    return {int(r["task_id"]): str(r["name"]) for r in rows if r["name"]}  # type: ignore[arg-type]
