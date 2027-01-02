import json
from datetime import UTC, datetime

import pytest

from app.auth import service as auth
from app.core.clock import FixedClock
from app.core.i18n import MESSAGES_DIR, Translator, load_messages
from app.push import notify

NOON_UTC = datetime(2026, 11, 2, 3, 0, tzinfo=UTC)  # 12:00 in Seoul


class Recorder:
    def __init__(self):
        self.calls = []

    def send(self, subscription, payload, ttl=86400):
        self.calls.append((subscription.endpoint, json.loads(payload)))
        return 201


@pytest.fixture
def tr():
    return Translator(load_messages(MESSAGES_DIR))


@pytest.fixture
def noon():
    return FixedClock(NOON_UTC)


@pytest.fixture
def sender():
    return Recorder()


class World:
    def __init__(self, db, clock):
        self.db, self.clock = db, clock
        self.ids = {}

    def user(self, name, **fields):
        u = auth.create_user(self.db, self.clock, name, "password1", **fields)
        self.ids[name] = int(u["id"])
        self.db.execute(
            "INSERT INTO push_devices (user_id, device_key, endpoint, p256dh, auth, created_at)"
            " VALUES (?, ?, ?, 'k', 'a', 'x')",
            (u["id"], f"key-{name}", f"https://fcm.googleapis.com/fcm/send/{name}"),
        )
        return self.ids[name]

    def subject(self, owner, kind="learn", name="영어"):
        row = self.db.execute(
            "INSERT INTO subjects (created_by, name, kind, created_at) VALUES (?, ?, ?, 'x')"
            " RETURNING id",
            (owner, name, kind),
        ).rows[0]
        return int(row["id"])

    def member(self, subject, user, role):
        self.db.execute(
            "INSERT INTO subject_members (subject_id, user_id, role, joined_at)"
            " VALUES (?, ?, ?, 'x')",
            (subject, user, role),
        )

    def task(self, subject, creator, assignees=(), title="읽기"):
        tid = int(
            self.db.execute(
                "INSERT INTO tasks (subject_id, created_by, title, created_at)"
                " VALUES (?, ?, ?, 'x') RETURNING id",
                (subject, creator, title),
            ).rows[0]["id"]
        )
        for a in assignees:
            self.db.execute(
                "INSERT INTO task_assignments (task_id, user_id) VALUES (?, ?)", (tid, a)
            )
        return tid

    def comment(self, task, user, body="비밀 댓글"):
        return int(
            self.db.execute(
                "INSERT INTO task_comments (task_id, user_id, body, created_at)"
                " VALUES (?, ?, ?, 'x') RETURNING id",
                (task, user, body),
            ).rows[0]["id"]
        )

    def pref_off(self, user, kind):
        self.db.execute(
            "INSERT INTO push_prefs (user_id, kind, enabled) VALUES (?, ?, 0)", (user, kind)
        )

    def leave(self, subject, user):
        self.db.execute(
            "UPDATE subject_members SET left_at = 'y' WHERE subject_id = ? AND user_id = ?",
            (subject, user),
        )

    def archive(self, subject):
        self.db.execute("UPDATE subjects SET archived_at = 'y' WHERE id = ?", (subject,))


@pytest.fixture
def w(db, noon):
    return World(db, noon)


@pytest.fixture
def learn(w):
    """A learn subject: teacher 가온, students 나래 and 다온, with a task given to both."""
    t, a, b = w.user("가온"), w.user("나래"), w.user("다온")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, a, "learner")
    w.member(s, b, "learner")
    return s, t, a, b, w.task(s, t, [a, b])


def test_new_task_goes_to_assigned_learners_not_the_actor(w, learn):
    s, t, a, b, task = learn
    assert notify.recipients_task_created(w.db, task, t) == [a, b]
    assert notify.recipients_task_created(w.db, task, a) == [t, b]


def test_new_task_by_learner_reaches_every_teacher(w, learn):
    s, t, a, b, task = learn
    t2 = w.user("하람")
    w.member(s, t2, "helper")
    assert notify.recipients_task_created(w.db, task, a) == [t, b, t2]


def test_new_task_by_teacher_skips_other_teachers(w, learn):
    s, t, a, b, task = learn
    t2 = w.user("하람")
    w.member(s, t2, "helper")
    assert notify.recipients_task_created(w.db, task, t) == [a, b]


def test_new_task_by_solo_learner_goes_to_all_supervisors(w):
    me, s1, s2 = w.user("나래"), w.user("가온"), w.user("하람")
    s = w.subject(me, kind="solo")
    w.member(s, me, "learner")
    w.member(s, s1, "helper")
    w.member(s, s2, "helper")
    task = w.task(s, me, [me])
    assert notify.recipients_task_created(w.db, task, me) == [s1, s2]


def test_new_task_in_together_goes_to_assigned_others_only(w):
    a, b, c = w.user("나래"), w.user("다온"), w.user("가온")
    s = w.subject(a, kind="together")
    for u in (a, b, c):
        w.member(s, u, "learner")
    task = w.task(s, a, [a, b])
    assert notify.recipients_task_created(w.db, task, a) == [b]


def test_new_task_by_learner_skips_left_archived_and_switched_off_teachers(w, learn):
    s, t, a, b, task = learn
    w.pref_off(t, "new_task")
    assert notify.recipients_task_created(w.db, task, a) == [b]
    w.db.execute("DELETE FROM push_prefs")
    w.leave(s, t)
    assert notify.recipients_task_created(w.db, task, a) == [b]
    w.archive(s)
    assert notify.recipients_task_created(w.db, task, a) == []


def test_new_task_by_learner_held_at_night_for_the_teacher(db, tr, sender):
    clock = FixedClock(datetime(2026, 11, 2, 14, 0, tzinfo=UTC))
    w = World(db, clock)
    t, a = w.user("가온"), w.user("나래")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, a, "learner")
    task = w.task(s, a, [a])
    assert notify.notify_task_created(db, clock, tr, sender, task, a) == 1
    assert sender.calls == []
    assert [(r["user_id"], r["kind"], r["actor_id"]) for r in pending(w)] == [(t, "new_task", a)]


def test_new_task_skips_left_archived_and_switched_off(w, learn):
    s, t, a, b, task = learn
    w.leave(s, a)
    assert notify.recipients_task_created(w.db, task, t) == [b]
    w.pref_off(b, "new_task")
    assert notify.recipients_task_created(w.db, task, t) == []


def test_new_task_off_does_not_affect_other_kinds(w, learn):
    s, t, a, b, task = learn
    w.pref_off(t, "new_task")
    assert notify.recipients_submitted(w.db, task, a) == [t]


def test_archived_subject_has_no_recipients(w, learn):
    s, t, a, b, task = learn
    c = w.comment(task, a)
    w.archive(s)
    assert notify.recipients_task_created(w.db, task, t) == []
    assert notify.recipients_submitted(w.db, task, a) == []
    assert notify.recipients_reviewed(w.db, task, a, t) == []
    assert notify.recipients_commented(w.db, task, c) == []


def test_submission_goes_to_teachers_only_in_learn(w, learn):
    s, t, a, b, task = learn
    assert notify.recipients_submitted(w.db, task, a) == [t]
    w.leave(s, t)
    # Nobody is left to check, so the other participants can.
    assert notify.recipients_submitted(w.db, task, a) == [b]


def test_submission_in_together_goes_to_all_other_participants(w):
    x, y, z = w.user("가온"), w.user("나래"), w.user("다온")
    s = w.subject(x, "together")
    for u in (x, y, z):
        w.member(s, u, "learner")
    task = w.task(s, x, [x, y, z])
    assert notify.recipients_submitted(w.db, task, y) == [x, z]
    w.leave(s, z)
    w.pref_off(x, "to_review")
    assert notify.recipients_submitted(w.db, task, y) == []


def test_solo_submission_notifies_nobody(w):
    x = w.user("가온")
    s = w.subject(x, "solo")
    w.member(s, x, "learner")
    assert notify.recipients_submitted(w.db, w.task(s, x, [x]), x) == []


def test_solo_submission_goes_to_the_helper(w):
    x = w.user("가온")
    h = w.user("나래")
    s = w.subject(x, "solo")
    w.member(s, x, "learner")
    w.member(s, h, "helper")
    assert notify.recipients_submitted(w.db, w.task(s, x, [x]), x) == [h]


def test_reviewed_goes_to_the_learner_only(w, learn):
    s, t, a, b, task = learn
    assert notify.recipients_reviewed(w.db, task, a, t) == [a]
    assert notify.recipients_reviewed(w.db, task, t, t) == []
    w.pref_off(a, "reviewed")
    assert notify.recipients_reviewed(w.db, task, a, t) == []


def test_reviewed_skips_a_learner_who_left(w, learn):
    s, t, a, b, task = learn
    w.leave(s, a)
    assert notify.recipients_reviewed(w.db, task, a, t) == []


def test_teacher_comment_goes_to_assignees_and_creator(w, learn):
    s, t, a, b, task = learn
    t2 = w.user("라온")
    w.member(s, t2, "helper")
    c = w.comment(task, t2)
    assert notify.recipients_commented(w.db, task, c) == [t, a, b]


def test_learner_comment_goes_to_creator_teachers_and_earlier_commenters_once(w, learn):
    s, t, a, b, task = learn
    t2 = w.user("라온")
    w.member(s, t2, "helper")
    w.comment(task, b)
    c = w.comment(task, a)
    later = w.comment(task, b)
    assert notify.recipients_commented(w.db, task, c) == sorted([t, t2, b])
    assert notify.recipients_commented(w.db, task, later) == sorted([t, t2, a])


def test_comment_skips_left_off_and_self(w, learn):
    s, t, a, b, task = learn
    w.comment(task, b)
    c = w.comment(task, a)
    w.leave(s, b)
    w.pref_off(t, "comment")
    assert notify.recipients_commented(w.db, task, c) == []


def test_comment_with_wrong_task_has_no_recipients(w, learn):
    s, t, a, b, task = learn
    assert notify.recipients_commented(w.db, task, 999) == []


def test_deadline_goes_to_that_learner_unless_off_or_left(w, learn, tr, sender):
    s, t, a, b, task = learn
    assert notify.notify_deadline(w.db, w.clock, tr, sender, task, a) == 1
    w.pref_off(a, "deadline")
    assert notify.notify_deadline(w.db, w.clock, tr, sender, task, a) == 0
    w.leave(s, b)
    assert notify.notify_deadline(w.db, w.clock, tr, sender, task, b) == 0


def test_deadline_url_is_the_today_page(w, learn, tr, sender, app):
    s, t, a, b, task = learn
    notify.notify_deadline(w.db, w.clock, tr, sender, task, a)
    url = sender.calls[-1][1]["url"]
    assert url == "/"
    from fastapi.testclient import TestClient

    c = TestClient(app, raise_server_exceptions=False)
    c.post("/login", data={"name": "나래", "password": "password1"})
    assert c.get(url).status_code == 200


def test_redo_text_differs_from_reviewed_in_every_language(w, tr, sender, noon):
    m = load_messages(MESSAGES_DIR)
    assert m["ko"]["push.notify.redo"] == "{name}님이 다시 해 달라고 했어요"
    assert m["zh"]["push.notify.redo"] == "{name}请你重做"
    assert m["en"]["push.notify.redo"] == "{name} asked you to try again"
    s = w.subject(w.user("가온"))
    a = w.user("나래")
    w.member(s, a, "learner")
    g = _goal(w, s, 1)
    notify.notify_goal_reviewed(w.db, noon, tr, sender, g, a, 1, redo=True)
    assert sender.calls[-1][1]["title"] == "가온님이 다시 해 달라고 했어요"
    assert sender.calls[-1][1]["kind"] == "redo"


def test_question_goes_to_assignees_and_creator_by_the_comment_switch(w, learn):
    s, t, a, b, task = learn
    assert notify.recipients_question(w.db, task, t) == [a, b]
    w.pref_off(a, "comment")
    assert notify.recipients_question(w.db, task, t) == [b]
    assert notify.recipients_question(w.db, task, b) == [t]


def test_held_lines_keep_who_did_it_and_the_result(db, tr, sender):
    clock = FixedClock(datetime(2026, 11, 2, 14, 0, tzinfo=UTC))
    w = World(db, clock)
    a, t = w.user("나래"), w.user("가온")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, a, "learner")
    task = w.task(s, t, [a])
    notify.notify_reviewed(db, clock, tr, sender, task, a, t, redo=True)
    notify.notify_task_question(db, clock, tr, sender, task, t)
    assert [(r["user_id"], r["kind"], r["actor_id"]) for r in pending(w)] == [
        (a, "redo", t),
        (a, "question", t),
    ]


def _goal(w, subject, creator):
    return int(
        w.db.execute(
            "INSERT INTO subject_goals (subject_id, text, created_by, created_at)"
            " VALUES (?, '책 끝내기', ?, 'x') RETURNING id",
            (subject, creator),
        ).rows[0]["id"]
    )


def test_goal_submission_goes_to_helpers_and_review_to_learner(w, learn, tr, sender):
    s, t, a, b, task = learn
    g = _goal(w, s, t)
    assert notify.recipients_goal_submitted(w.db, g, a) == [t]
    assert notify.recipients_goal_reviewed(w.db, g, a, t) == [a]
    assert notify.recipients_goal_reviewed(w.db, 999, a, t) == []
    assert notify.notify_goal_submitted(w.db, w.clock, tr, sender, g, a) == 1
    payload = sender.calls[-1][1]
    assert payload["url"] == f"/subjects/{s}/goals/{g}/achievement"
    assert "책 끝내기" in payload["body"]


def test_goal_notification_held_at_night_keeps_the_goal_id(db, tr, sender):
    clock = FixedClock(datetime(2026, 11, 2, 14, 0, tzinfo=UTC))
    w = World(db, clock)
    a, t = w.user("나래"), w.user("가온")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, a, "learner")
    g = _goal(w, s, t)
    notify.notify_goal_submitted(db, clock, tr, sender, g, a)
    assert [(r["user_id"], r["task_id"], r["goal_id"]) for r in pending(w)] == [(t, None, g)]


@pytest.mark.parametrize(
    ("lang", "title", "body"),
    [
        ("ko", "나래님이 제출했어요", "영어 · 읽기"),
        ("zh", "나래提交了", "영어 · 읽기"),
        ("en", "나래 submitted their work", "영어 · 읽기"),
    ],
)
def test_text_is_in_the_receivers_language(w, tr, sender, noon, lang, title, body):
    a = w.user("나래")
    t = w.user("가온", lang=lang)
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, a, "learner")
    task = w.task(s, t, [a])
    w.db.execute(
        "INSERT INTO task_submissions (assignment_id, body, link, submitted_on, created_at)"
        " VALUES (1, '제출 글 비밀', 'https://x.example/secret', 'd', 'x')"
    )
    assert notify.notify_submitted(w.db, noon, tr, sender, task, a) == 1
    ((_, payload),) = sender.calls
    assert payload["title"] == title
    assert payload["body"] == body
    dumped = json.dumps(payload, ensure_ascii=False)
    assert "비밀" not in dumped and "secret" not in dumped


def test_comment_text_is_left_out_of_the_push(w, learn, tr, sender, noon):
    s, t, a, b, task = learn
    c = w.comment(task, a, "질문 내용 abc")
    assert notify.notify_commented(w.db, noon, tr, sender, task, c) == 1
    ((_, payload),) = sender.calls
    assert "abc" not in json.dumps(payload, ensure_ascii=False)
    assert payload["kind"] == "comment"
    assert payload["url"] == f"/subjects/{s}/tasks/{task}?open=comments#comments"


def test_one_push_per_person_even_with_two_devices(w, learn, tr, sender, noon):
    s, t, a, b, task = learn
    w.db.execute(
        "INSERT INTO push_devices (user_id, device_key, endpoint, p256dh, auth, created_at)"
        " VALUES (?, 'k2', 'https://fcm.googleapis.com/fcm/send/second', 'k', 'a', 'x')",
        (a,),
    )
    assert notify.notify_task_created(w.db, noon, tr, sender, task, t) == 2
    assert len(sender.calls) == 3  # a's two devices and b's one; handled counts people


def pending(w):
    return w.db.execute("SELECT * FROM push_pending ORDER BY id").rows


@pytest.mark.parametrize(
    ("utc", "tz", "held"),
    [
        (datetime(2026, 11, 2, 12, 59, tzinfo=UTC), "Asia/Seoul", False),  # 21:59
        (datetime(2026, 11, 2, 13, 0, tzinfo=UTC), "Asia/Seoul", True),  # 22:00
        (datetime(2026, 11, 2, 22, 59, tzinfo=UTC), "Asia/Seoul", True),  # 07:59
        (datetime(2026, 11, 2, 23, 0, tzinfo=UTC), "Asia/Seoul", False),  # 08:00
        (datetime(2026, 11, 2, 16, 29, tzinfo=UTC), "Asia/Kolkata", False),  # 21:59
        (datetime(2026, 11, 2, 16, 30, tzinfo=UTC), "Asia/Kolkata", True),  # 22:00
        (datetime(2026, 11, 3, 2, 29, tzinfo=UTC), "Asia/Kolkata", True),  # 07:59
        (datetime(2026, 11, 3, 2, 30, tzinfo=UTC), "Asia/Kolkata", False),  # 08:00
    ],
)
def test_night_hold_follows_the_receivers_time(db, tr, sender, utc, tz, held):
    clock = FixedClock(utc)
    w = World(db, clock)
    t = w.user("가온")
    a = w.user("나래", timezone=tz)
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, a, "learner")
    task = w.task(s, t, [a])
    assert notify.notify_task_created(db, clock, tr, sender, task, t) == 1
    rows = pending(w)
    if held:
        assert sender.calls == []
        assert [(r["user_id"], r["kind"], r["subject_id"], r["task_id"]) for r in rows] == [
            (a, "new_task", s, task)
        ]
    else:
        assert rows == []
        assert len(sender.calls) == 1


def test_night_is_decided_per_receiver(db, tr, sender):
    clock = FixedClock(datetime(2026, 11, 2, 13, 30, tzinfo=UTC))  # 22:30 Seoul, 13:30 London
    w = World(db, clock)
    t = w.user("가온")
    a = w.user("나래", timezone="Asia/Seoul")
    b = w.user("다온", timezone="Europe/London")
    s = w.subject(t)
    for u, r in ((t, "helper"), (a, "learner"), (b, "learner")):
        w.member(s, u, r)
    task = w.task(s, t, [a, b])
    notify.notify_task_created(db, clock, tr, sender, task, t)
    assert [r["user_id"] for r in pending(w)] == [a]
    assert len(sender.calls) == 1


def test_users_without_devices_are_not_held(db, tr, sender):
    clock = FixedClock(datetime(2026, 11, 2, 14, 0, tzinfo=UTC))
    w = World(db, clock)
    t = w.user("가온")
    a = w.user("나래")
    db.execute("DELETE FROM push_devices WHERE user_id = ?", (a,))
    s = w.subject(t)
    w.member(s, a, "learner")
    task = w.task(s, t, [a])
    assert notify.notify_task_created(db, clock, tr, sender, task, t) == 0
    assert pending(w) == []


def test_comment_held_at_night_keeps_the_comment_id(db, tr, sender):
    clock = FixedClock(datetime(2026, 11, 2, 14, 0, tzinfo=UTC))
    w = World(db, clock)
    t = w.user("가온")
    a = w.user("나래")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, a, "learner")
    task = w.task(s, t, [a])
    c = w.comment(task, a)
    notify.notify_commented(db, clock, tr, sender, task, c)
    assert [(r["user_id"], r["comment_id"]) for r in pending(w)] == [(t, c)]


def test_notify_keys_match_in_all_languages():
    m = load_messages(MESSAGES_DIR)
    keys = {lang: {k for k in m[lang] if k.startswith("push.notify.")} for lang in m}
    assert keys["ko"] == keys["zh"] == keys["en"]
    assert keys["ko"] >= {
        f"push.notify.{k}"
        for k in (
            "new_task",
            "to_review",
            "reviewed",
            "redo",
            "comment",
            "question",
            "deadline",
            "body",
        )
    }


def test_mixed_languages_wait_three_seconds_in_total(w, tr, noon):
    import time

    from app.push import sender as senders

    class Slow:
        def send(self, subscription, payload, ttl=86400):
            time.sleep(10)
            return 201

    t = w.user("가온")
    s = w.subject(t)
    w.member(s, t, "helper")
    learners = [w.user(f"학생{lang}", lang=lang) for lang in ("ko", "zh", "en")]
    for u in learners:
        w.member(s, u, "learner")
    task = w.task(s, t, learners)
    started = time.monotonic()
    notify.notify_task_created(w.db, noon, tr, Slow(), task, t)
    assert time.monotonic() - started < senders.SEND_TIMEOUT + 1.5


def test_no_sender_does_nothing_and_asks_nothing(w, learn, tr):
    s, t, a, b, task = learn

    class Counting:
        def __init__(self, db):
            self.db, self.n = db, 0

        def execute(self, sql, params=()):
            self.n += 1
            return self.db.execute(sql, params)

    db = Counting(w.db)
    assert notify.notify_task_created(db, w.clock, tr, None, task, t) == 0
    assert db.n == 0


def test_delivery_reads_users_and_devices_in_one_query(w, learn, tr, sender):
    s, t, a, b, task = learn

    class Counting:
        def __init__(self, db):
            self.db, self.sql = db, []

        def execute(self, sql, params=()):
            self.sql.append(sql)
            return self.db.execute(sql, params)

    db = Counting(w.db)
    notify._deliver(db, w.clock, tr, sender, "new_task", task, [a, b], t)
    assert sum("push_devices" in q and "JOIN" in q for q in db.sql) == 1
    assert not any(q.startswith("SELECT * FROM") for q in db.sql)
    assert len(sender.calls) == 2
