"""Scheduled notifications: the deadline reminder and the night's held-back ones."""

import json
import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from datetime import time as dtime
from zoneinfo import ZoneInfo

from app.core.clock import Clock
from app.core.db import Database, Value
from app.core.i18n import Translator
from app.push import notify, service
from app.push.sender import Sender
from app.tasks.nudges import NUDGEABLE
from app.tasks.service import VISIBLE_ASSIGNMENT

logger = logging.getLogger(__name__)

DEADLINE_FROM = dtime(18, 0)
BUDGET_SECONDS = 20.0
PENDING_TTL = 86400
MIN_TTL = 60

Person = dict[str, Value]


def _local(clock: Clock, user: Person) -> datetime:
    return clock.now().astimezone(ZoneInfo(str(user["timezone"])))


def _in_deadline_window(local: datetime) -> bool:
    return DEADLINE_FROM <= local.time() < notify.NIGHT_START


def _until_midnight(local: datetime) -> int:
    midnight = datetime.combine(local.date() + timedelta(days=1), dtime(0, 0), local.tzinfo)
    return max(MIN_TTL, int((midnight - local).total_seconds()))


def _people(db: Database) -> dict[int, tuple[Person, list[dict]]]:
    """Every user with a registered device: their row (language, timezone) and the devices."""
    rows = db.execute(
        "SELECT u.id AS user_id, u.lang AS lang, u.timezone AS timezone, d.id AS id,"
        " d.endpoint AS endpoint, d.p256dh AS p256dh, d.auth AS auth"
        " FROM push_devices d JOIN users u ON u.id = d.user_id ORDER BY u.id, d.id"
    ).rows
    people: dict[int, tuple[Person, list[dict]]] = {}
    for row in rows:
        people.setdefault(int(row["user_id"]), (row, []))[1].append(row)  # type: ignore[arg-type]
    return people


def _due_counts(db: Database, dates: set[date], user_ids: list[int]) -> dict[tuple[int, str], int]:
    """Unsubmitted (to do, or asked to redo) tasks per user and due date."""
    day_marks = ", ".join("?" * len(dates))
    user_marks = ", ".join("?" * len(user_ids))
    rows = db.execute(
        "SELECT a.user_id AS user_id, t.due_date AS due_date, COUNT(*) AS n"
        " FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        " JOIN subjects s ON s.id = t.subject_id"
        f" WHERE t.due_date IN ({day_marks}) AND a.user_id IN ({user_marks})"
        " AND a.status IN ('todo', 'redo') AND s.archived_at IS NULL"
        f" AND {VISIBLE_ASSIGNMENT}"
        " AND NOT EXISTS (SELECT 1 FROM push_prefs p WHERE p.user_id = a.user_id"
        " AND p.kind = 'deadline' AND p.enabled = 0)"
        " GROUP BY a.user_id, t.due_date",
        tuple(d.isoformat() for d in dates) + tuple(user_ids),
    ).rows
    return {(int(r["user_id"]), str(r["due_date"])): int(r["n"]) for r in rows}  # type: ignore[arg-type]


def _send_deadlines(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender,
    people: dict[int, tuple[Person, list[dict]]],
    has_time: Callable[[], bool],
) -> int:
    window = {
        uid: _local(clock, person)
        for uid, (person, _) in people.items()
        if _in_deadline_window(_local(clock, person))
    }
    if not window:
        return 0
    counts = _due_counts(db, {local.date() for local in window.values()}, list(window))
    sent = 0
    for uid, local in window.items():
        count = counts.get((uid, local.date().isoformat()), 0)
        if not count:
            continue
        # Look at the time before taking the day, so a day is never taken without a send.
        if not has_time():
            break
        taken = db.execute(
            "INSERT INTO push_deadline_sent (user_id, date) VALUES (?, ?)"
            " ON CONFLICT (user_id, date) DO NOTHING RETURNING id",
            (uid, local.date().isoformat()),
        ).rows
        if not taken:
            continue
        person, devices = people[uid]
        lang = str(person["lang"])
        payload = json.dumps(
            {
                "kind": "deadline",
                "title": translator.t(lang, "push.jobs.deadline", count=count),
                "body": translator.t(lang, "push.jobs.body"),
                "url": "/",
            },
            ensure_ascii=False,
        )
        service.deliver(db, sender, devices, payload, ttl=_until_midnight(local))
        sent += 1
    return sent


def _live(db: Database, sql: str, ids: list[int], *params: Value) -> set[int]:
    if not ids:
        return set()
    marks = ", ".join("?" * len(ids))
    return {
        int(r["id"])  # type: ignore[arg-type]
        for r in db.execute(sql.format(marks=marks), (*ids, *params)).rows
    }


def _kept(db: Database, user_id: int, rows: list[dict[str, Value]]) -> list[dict[str, Value]]:
    """Drop what was switched off or deleted since, or whose subject is archived or left."""
    off = {
        str(r["kind"])
        for r in db.execute(
            "SELECT kind FROM push_prefs WHERE user_id = ? AND enabled = 0", (user_id,)
        ).rows
    }
    rows = [r for r in rows if notify.SWITCH.get(str(r["kind"]), str(r["kind"])) not in off]
    # A nudge is moot once the person has submitted since.
    marks = ", ".join("?" * len(NUDGEABLE))
    nudged = sorted({int(r["task_id"]) for r in rows if r["kind"] == "nudge"})  # type: ignore[arg-type]
    still_open = _live(
        db,
        "SELECT a.task_id AS id FROM task_assignments a"
        f" WHERE a.task_id IN ({{marks}}) AND a.user_id = ? AND a.status IN ({marks})",
        nudged,
        user_id,
        *NUDGEABLE,
    )
    rows = [r for r in rows if r["kind"] != "nudge" or int(r["task_id"]) in still_open]  # type: ignore[arg-type]
    member = (
        " AND s.archived_at IS NULL AND EXISTS (SELECT 1 FROM subject_members m"
        " WHERE m.subject_id = s.id AND m.user_id = ? AND m.left_at IS NULL)"
    )
    live_tasks = _live(
        db,
        "SELECT t.id FROM tasks t JOIN subjects s ON s.id = t.subject_id"
        " WHERE t.id IN ({marks})" + member,
        sorted({int(r["task_id"]) for r in rows if r["task_id"] is not None}),  # type: ignore[arg-type]
        user_id,
    )
    live_goals = _live(
        db,
        "SELECT g.id FROM subject_goals g JOIN subjects s ON s.id = g.subject_id"
        " WHERE g.id IN ({marks})" + member,
        sorted({int(r["goal_id"]) for r in rows if r["goal_id"] is not None}),  # type: ignore[arg-type]
        user_id,
    )
    live_comments = _live(
        db,
        "SELECT id FROM task_comments WHERE id IN ({marks})",
        sorted({int(r["comment_id"]) for r in rows if r["comment_id"] is not None}),  # type: ignore[arg-type]
    )
    card_ids = sorted({int(r["card_id"]) for r in rows if r["card_id"] is not None})  # type: ignore[arg-type]
    live_cards = _live(
        db,
        "SELECT c.id FROM cards c JOIN subjects s ON s.id = c.subject_id"
        " WHERE c.id IN ({marks}) AND s.cards_enabled = 1" + member,
        card_ids,
        user_id,
    )
    empty_cards = _live(db, "SELECT id FROM cards WHERE id IN ({marks}) AND back = ''", card_ids)

    def alive(r: dict[str, Value]) -> bool:
        if r["card_id"] is not None:
            card_id = int(r["card_id"])  # type: ignore[arg-type]
            # An ask is moot once someone has filled the card.
            return card_id in live_cards and (r["kind"] != "card_ask" or card_id in empty_cards)
        if r["comment_id"] is not None and int(r["comment_id"]) not in live_comments:  # type: ignore[arg-type]
            return False
        if r["goal_id"] is not None:
            return int(r["goal_id"]) in live_goals  # type: ignore[arg-type]
        return r["task_id"] is not None and int(r["task_id"]) in live_tasks  # type: ignore[arg-type]

    return [r for r in rows if alive(r)]


def _send_pending(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender,
    people: dict[int, tuple[Person, list[dict]]],
    has_time: Callable[[], bool],
) -> int:
    held = db.execute(
        "SELECT DISTINCT p.user_id AS user_id, u.timezone AS timezone"
        " FROM push_pending p JOIN users u ON u.id = p.user_id"
    ).rows
    waiting: list[int] = []
    for row in held:
        uid = int(row["user_id"])  # type: ignore[arg-type]
        if notify.is_night(clock, str(row["timezone"])):
            continue
        if uid in people:
            waiting.append(uid)
        else:
            # No device is left to send to: the held-back ones would stay for good.
            db.execute("DELETE FROM push_pending WHERE user_id = ?", (uid,))
    sent = 0
    for uid in waiting:
        if not has_time():
            break
        # Taking the rows is what claims them: only the call that deletes them sends.
        rows = db.execute(
            "DELETE FROM push_pending WHERE user_id = ?"
            " RETURNING kind, subject_id, task_id, comment_id, goal_id, card_id, actor_id",
            (uid,),
        ).rows
        items = _kept(db, uid, rows)
        if not items:
            continue
        person, devices = people[uid]
        lang = str(person["lang"])
        if len(items) == 1:
            item = items[0]
            if item["card_id"] is not None:
                task = notify._card(db, int(item["card_id"]))  # type: ignore[arg-type]
            elif item["goal_id"] is not None:
                task = notify._goal(db, int(item["goal_id"]))  # type: ignore[arg-type]
            else:
                task = notify._task(db, int(item["task_id"]))  # type: ignore[arg-type]
            if task is None:
                continue
            payload = notify.payload_for(
                translator,
                lang,
                str(item["kind"]),
                task,
                notify._name(db, item["actor_id"]),  # type: ignore[arg-type]
            )
        else:
            payload = json.dumps(
                {
                    "kind": "pending",
                    "title": translator.t(lang, "push.jobs.overnight", count=len(items)),
                    "body": translator.t(lang, "push.jobs.body"),
                    "url": "/",
                },
                ensure_ascii=False,
            )
        service.deliver(db, sender, devices, payload, ttl=PENDING_TTL)
        sent += 1
    return sent


def run(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    budget: float = BUDGET_SECONDS,
    monotonic: Callable[[], float] = time.monotonic,
) -> int:
    """Send the held-back and the deadline notifications; return how many people got one.

    What does not fit in the budget is left for the next call. Nothing is sent twice: both
    kinds are claimed in the database before they are sent, and a failed send is not retried.
    """
    if sender is None:
        return 0
    started = monotonic()

    def has_time() -> bool:
        return monotonic() - started < budget

    people = _people(db)
    if not people:
        return 0
    return _send_pending(db, clock, translator, sender, people, has_time) + _send_deadlines(
        db, clock, translator, sender, people, has_time
    )
