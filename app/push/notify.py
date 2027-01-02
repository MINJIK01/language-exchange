"""Making notifications: who gets one, what it says, and holding it back at night."""

import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.clock import Clock
from app.core.db import Database, Value
from app.core.i18n import Translator
from app.push import service
from app.push.sender import Sender

NIGHT_START = time(22, 0)
NIGHT_END = time(8, 0)
# The text kinds that have no switch of their own follow another kind's switch.
SWITCH = {
    "redo": "reviewed",
    "question": "comment",
    "card_ask": "card",
    "card_explained": "card",
}
# Card notices go to a person at most once an hour per subject and kind.
CARD_KINDS = ("card_ask", "card_explained")
CARD_INTERVAL = timedelta(hours=1)


def is_night(clock: Clock, tz_name: str) -> bool:
    """Whether it is 22:00 up to (not including) 08:00 where the user is."""
    local = clock.now().astimezone(ZoneInfo(tz_name)).time()
    return local >= NIGHT_START or local < NIGHT_END


def _ids(db: Database, sql: str, params: tuple[Value, ...]) -> set[int]:
    return {int(r["user_id"]) for r in db.execute(sql, params).rows}  # type: ignore[arg-type]


def _task(db: Database, task_id: int) -> dict[str, Value] | None:
    """The task with its subject's name and kind, None for a missing task or archived subject."""
    rows = db.execute(
        "SELECT t.id, t.subject_id, t.title, t.created_by, s.name AS subject_name, s.kind"
        " FROM tasks t JOIN subjects s ON s.id = t.subject_id"
        " WHERE t.id = ? AND s.archived_at IS NULL",
        (task_id,),
    ).rows
    return rows[0] if rows else None


def _goal(db: Database, goal_id: int) -> dict[str, Value] | None:
    """The goal shaped like a task (its text as the title), None for a missing or archived one."""
    rows = db.execute(
        "SELECT NULL AS id, g.subject_id, g.text AS title, g.id AS goal_id, g.created_by,"
        " s.name AS subject_name, s.kind"
        " FROM subject_goals g JOIN subjects s ON s.id = g.subject_id"
        " WHERE g.id = ? AND s.archived_at IS NULL",
        (goal_id,),
    ).rows
    return rows[0] if rows else None


def _card(db: Database, card_id: int) -> dict[str, Value] | None:
    """The card shaped like a task (its front as the title), None for a missing card or a
    subject that is archived or has cards switched off."""
    rows = db.execute(
        "SELECT NULL AS id, c.subject_id, c.front AS title, c.id AS card_id, c.created_by,"
        " c.filled_by, c.back, s.name AS subject_name, s.kind"
        " FROM cards c JOIN subjects s ON s.id = c.subject_id"
        " WHERE c.id = ? AND s.archived_at IS NULL AND s.cards_enabled = 1",
        (card_id,),
    ).rows
    return rows[0] if rows else None


def _members(db: Database, subject_id: int, role: str | None = None) -> set[int]:
    sql = "SELECT user_id FROM subject_members WHERE subject_id = ? AND left_at IS NULL"
    params: tuple[Value, ...] = (subject_id,)
    if role:
        sql += " AND role = ?"
        params += (role,)
    return _ids(db, sql, params)


def checker_ids(db: Database, subject_id: int, kind: str) -> set[int]:
    """Who checks submissions: the teachers or supervisors, else (or when together) everyone."""
    # The sender condition in tasks.nudges.nudge (its INSERT) is the same rule: change both.
    found = _members(db, subject_id, "helper") if kind != "together" else set()
    # Together subjects, and subjects nobody is left to check, go to every participant.
    return found or _members(db, subject_id)


def _assignees(db: Database, task_id: int) -> set[int]:
    return _ids(db, "SELECT user_id FROM task_assignments WHERE task_id = ?", (task_id,))


def _finish(
    db: Database, task: dict[str, Value], candidates: set[int], actor_id: int | None, kind: str
) -> list[int]:
    """Keep the current members who did not switch the kind off and are not the actor."""
    wanted = candidates & _members(db, int(task["subject_id"]))  # type: ignore[arg-type]
    wanted.discard(actor_id)  # type: ignore[arg-type]
    off = _ids(
        db,
        "SELECT user_id FROM push_prefs WHERE kind = ? AND enabled = 0",
        (SWITCH.get(kind, kind),),
    )
    return sorted(wanted - off)


def recipients_task_created(db: Database, task_id: int, actor_id: int) -> list[int]:
    task = _task(db, task_id)
    if task is None:
        return []
    found = _assignees(db, task_id)
    subject_id = int(task["subject_id"])  # type: ignore[arg-type]
    # A learner adding a task also tells the teachers or supervisors; together has no such role.
    if task["kind"] in ("learn", "solo") and actor_id in _members(db, subject_id, "learner"):
        found |= _members(db, subject_id, "helper")
    return _finish(db, task, found, actor_id, "new_task")


def recipients_question(db: Database, task_id: int, actor_id: int) -> list[int]:
    """The assignees and the creator of the task, unless they switched comments off."""
    task = _task(db, task_id)
    if task is None:
        return []
    found = _assignees(db, task_id) | {int(task["created_by"])}  # type: ignore[arg-type]
    return _finish(db, task, found, actor_id, "question")


def recipients_submitted(db: Database, task_id: int, actor_id: int) -> list[int]:
    """Teachers or supervisors of a learn or solo subject; every participant of a together one."""
    task = _task(db, task_id)
    if task is None:
        return []
    subject_id = int(task["subject_id"])  # type: ignore[arg-type]
    found = checker_ids(db, subject_id, str(task["kind"]))
    return _finish(db, task, found, actor_id, "to_review")


def recipients_goal_submitted(db: Database, goal_id: int, actor_id: int) -> list[int]:
    goal = _goal(db, goal_id)
    if goal is None:
        return []
    subject_id = int(goal["subject_id"])  # type: ignore[arg-type]
    found = checker_ids(db, subject_id, str(goal["kind"]))
    return _finish(db, goal, found, actor_id, "to_review")


def recipients_goal_reviewed(
    db: Database, goal_id: int, learner_id: int, actor_id: int
) -> list[int]:
    goal = _goal(db, goal_id)
    if goal is None:
        return []
    return _finish(db, goal, {learner_id}, actor_id, "reviewed")


def recipients_reviewed(db: Database, task_id: int, learner_id: int, actor_id: int) -> list[int]:
    task = _task(db, task_id)
    if task is None:
        return []
    return _finish(db, task, {learner_id}, actor_id, "reviewed")


def recipients_nudged(db: Database, task_id: int, recipient_id: int, actor_id: int) -> list[int]:
    task = _task(db, task_id)
    if task is None:
        return []
    return _finish(db, task, {recipient_id}, actor_id, "nudge")


def recipients_commented(db: Database, task_id: int, comment_id: int) -> list[int]:
    task = _task(db, task_id)
    comment = db.execute(
        "SELECT user_id, created_at FROM task_comments WHERE id = ? AND task_id = ?",
        (comment_id, task_id),
    ).rows
    if task is None or not comment:
        return []
    writer = int(comment[0]["user_id"])  # type: ignore[arg-type]
    subject_id = int(task["subject_id"])  # type: ignore[arg-type]
    helpers = _members(db, subject_id, "helper")
    creator = int(task["created_by"])  # type: ignore[arg-type]
    if writer in helpers:
        found = _assignees(db, task_id) | {creator}
    else:
        earlier = _ids(
            db,
            "SELECT user_id FROM task_comments WHERE task_id = ? AND id < ?",
            (task_id, comment_id),
        )
        found = {creator} | helpers | earlier
    return _finish(db, task, found, writer, "comment")


def _name(db: Database, user_id: int | None) -> str:
    if user_id is None:
        return ""
    rows = db.execute("SELECT name FROM users WHERE id = ?", (user_id,)).rows
    return str(rows[0]["name"]) if rows else ""


def payload_for(
    translator: Translator,
    lang: str,
    kind: str,
    task: dict[str, Value],
    actor_name: str,
) -> str:
    """Only the sender's name, the action, the subject and the task title: nothing written."""
    title = translator.t(lang, f"push.notify.{kind}", name=actor_name)
    body = translator.t(lang, "push.notify.body", subject=task["subject_name"], title=task["title"])
    if task.get("card_id") is not None:
        url = f"/subjects/{task['subject_id']}/cards/{task['card_id']}"
    elif task.get("goal_id") is not None:
        url = f"/subjects/{task['subject_id']}/goals/{task['goal_id']}/achievement"
    elif kind == "deadline":
        url = "/"
    else:
        url = f"/subjects/{task['subject_id']}/tasks/{task['id']}"
        if kind == "comment":
            url += "?open=comments#comments"
    return json.dumps({"kind": kind, "title": title, "body": body, "url": url}, ensure_ascii=False)


def _stamp(moment: datetime) -> str:
    """A fixed-width UTC text, so that comparing the texts compares the moments."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _take_card_slot(
    db: Database, clock: Clock, user_id: int, card: dict[str, Value], kind: str
) -> bool:
    """Claim the hour for this person, subject and kind in one statement; False if it is taken."""
    now = clock.now()
    rows = db.execute(
        "INSERT INTO card_notice_log (recipient_id, subject_id, kind, sent_at)"
        " VALUES (?, ?, ?, ?)"
        " ON CONFLICT (recipient_id, subject_id, kind) DO UPDATE SET sent_at = excluded.sent_at"
        " WHERE card_notice_log.sent_at <= ? RETURNING id",
        (user_id, card["subject_id"], kind, _stamp(now), _stamp(now - CARD_INTERVAL)),
    ).rows
    return bool(rows)


def _deliver(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    kind: str,
    task_id: int | None,
    user_ids: list[int],
    actor_id: int | None,
    comment_id: int | None = None,
    goal_id: int | None = None,
    card_id: int | None = None,
) -> int:
    """Send now, or keep in push_pending when it is night for the receiver. Returns the count."""
    if card_id is not None:
        task = _card(db, card_id)
    elif goal_id is not None:
        task = _goal(db, goal_id)
    else:
        task = _task(db, task_id)  # type: ignore[arg-type]
    if task is None:
        return 0
    if not user_ids:
        return 0
    marks = ", ".join("?" * len(user_ids))
    rows = db.execute(
        "SELECT u.id AS user_id, u.lang AS lang, u.timezone AS timezone, d.id AS id,"
        " d.endpoint AS endpoint, d.p256dh AS p256dh, d.auth AS auth"
        " FROM users u JOIN push_devices d ON d.user_id = u.id"
        f" WHERE u.id IN ({marks}) ORDER BY u.id, d.id",
        tuple(user_ids),
    ).rows
    if not rows:
        return 0
    people: dict[int, tuple[dict[str, Value], list[dict]]] = {}
    for row in rows:
        people.setdefault(int(row["user_id"]), (row, []))[1].append(row)  # type: ignore[arg-type]
    actor_name = _name(db, actor_id)
    handled = 0
    texts: dict[int, str] = {}
    devices_by_id: dict[int, dict] = {}
    for user_id in user_ids:
        if user_id not in people:
            continue
        user, devices = people[user_id]
        if kind in CARD_KINDS and not _take_card_slot(db, clock, user_id, task, kind):
            continue
        handled += 1
        if is_night(clock, str(user["timezone"])):
            db.execute(
                "INSERT INTO push_pending (user_id, kind, subject_id, task_id, comment_id,"
                " goal_id, card_id, actor_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    kind,
                    task["subject_id"],
                    task_id,
                    comment_id,
                    goal_id,
                    card_id,
                    actor_id,
                    clock.now().isoformat(),
                ),
            )
        else:
            payload = payload_for(translator, str(user["lang"]), kind, task, actor_name)
            for device in devices:
                texts[int(device["id"])] = payload
                devices_by_id[int(device["id"])] = device
    if texts:
        service.deliver(db, sender, list(devices_by_id.values()), texts)
    return handled


def notify_task_created(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    task_id: int,
    actor_id: int,
) -> int:
    if sender is None:
        return 0
    ids = recipients_task_created(db, task_id, actor_id)
    return _deliver(db, clock, translator, sender, "new_task", task_id, ids, actor_id)


def notify_task_question(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    task_id: int,
    actor_id: int,
) -> int:
    if sender is None:
        return 0
    ids = recipients_question(db, task_id, actor_id)
    return _deliver(db, clock, translator, sender, "question", task_id, ids, actor_id)


def notify_goal_submitted(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    goal_id: int,
    actor_id: int,
) -> int:
    if sender is None:
        return 0
    ids = recipients_goal_submitted(db, goal_id, actor_id)
    return _deliver(db, clock, translator, sender, "to_review", None, ids, actor_id, None, goal_id)


def notify_goal_reviewed(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    goal_id: int,
    learner_id: int,
    actor_id: int,
    redo: bool = False,
) -> int:
    if sender is None:
        return 0
    ids = recipients_goal_reviewed(db, goal_id, learner_id, actor_id)
    kind = "redo" if redo else "reviewed"
    return _deliver(db, clock, translator, sender, kind, None, ids, actor_id, None, goal_id)


def notify_submitted(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    task_id: int,
    actor_id: int,
) -> int:
    if sender is None:
        return 0
    ids = recipients_submitted(db, task_id, actor_id)
    return _deliver(db, clock, translator, sender, "to_review", task_id, ids, actor_id)


def notify_reviewed(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    task_id: int,
    learner_id: int,
    actor_id: int,
    redo: bool = False,
) -> int:
    if sender is None:
        return 0
    ids = recipients_reviewed(db, task_id, learner_id, actor_id)
    kind = "redo" if redo else "reviewed"
    return _deliver(db, clock, translator, sender, kind, task_id, ids, actor_id)


def notify_commented(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    task_id: int,
    comment_id: int,
) -> int:
    if sender is None:
        return 0
    ids = recipients_commented(db, task_id, comment_id)
    rows = db.execute("SELECT user_id FROM task_comments WHERE id = ?", (comment_id,)).rows
    actor = int(rows[0]["user_id"]) if rows else None  # type: ignore[arg-type]
    return _deliver(db, clock, translator, sender, "comment", task_id, ids, actor, comment_id)


def notify_nudged(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    task_id: int,
    recipient_id: int,
    actor_id: int,
) -> int:
    if sender is None:
        return 0
    ids = recipients_nudged(db, task_id, recipient_id, actor_id)
    return _deliver(db, clock, translator, sender, "nudge", task_id, ids, actor_id)


def notify_deadline(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    task_id: int,
    user_id: int,
) -> int:
    if sender is None:
        return 0
    task = _task(db, task_id)
    if task is None:
        return 0
    ids = _finish(db, task, {user_id}, None, "deadline")
    return _deliver(db, clock, translator, sender, "deadline", task_id, ids, None)


def recipients_card_asked(db: Database, card_id: int, actor_id: int) -> list[int]:
    """Whoever sees "to explain" for the card: the teachers or supervisors, else everyone."""
    card = _card(db, card_id)
    if card is None or card["back"] != "":
        return []
    found = checker_ids(db, int(card["subject_id"]), str(card["kind"]))  # type: ignore[arg-type]
    return _finish(db, card, found, actor_id, "card_ask")


def recipients_card_explained(db: Database, card_id: int, actor_id: int) -> list[int]:
    """The one who asked, when someone else filled the card."""
    card = _card(db, card_id)
    if card is None:
        return []
    return _finish(db, card, {int(card["created_by"])}, actor_id, "card_explained")  # type: ignore[arg-type]


def notify_card_asked(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    card_id: int,
    actor_id: int,
) -> int:
    if sender is None:
        return 0
    ids = recipients_card_asked(db, card_id, actor_id)
    return _deliver(db, clock, translator, sender, "card_ask", None, ids, actor_id, card_id=card_id)


def notify_card_explained(
    db: Database,
    clock: Clock,
    translator: Translator,
    sender: Sender | None,
    card_id: int,
    actor_id: int,
) -> int:
    if sender is None:
        return 0
    ids = recipients_card_explained(db, card_id, actor_id)
    return _deliver(
        db, clock, translator, sender, "card_explained", None, ids, actor_id, card_id=card_id
    )
