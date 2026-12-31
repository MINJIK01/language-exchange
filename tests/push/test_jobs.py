import json
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.i18n import MESSAGES_DIR, Translator, load_messages
from app.main import create_app
from app.push import jobs
from tests.push.test_notify import Recorder, World

# 2026-11-02: 19:00 in Seoul (UTC+9), 10:00 UTC.
EVENING = datetime(2026, 11, 2, 10, 0, tzinfo=UTC)
TODAY = "2026-11-02"


class LockedRecorder(Recorder):
    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()

    def send(self, subscription, payload, ttl=86400):
        with self.lock:
            self.calls.append((subscription.endpoint, json.loads(payload), ttl))
        return 201


@pytest.fixture
def tr():
    return Translator(load_messages(MESSAGES_DIR))


@pytest.fixture
def sender():
    return LockedRecorder()


def make(db, at=EVENING):
    return World(db, FixedClock(at))


def due_task(w, subject, creator, learner, due=TODAY, status="todo", title="읽기"):
    tid = w.task(subject, creator, [learner], title=title)
    w.db.execute("UPDATE tasks SET due_date = ? WHERE id = ?", (due, tid))
    w.db.execute(
        "UPDATE task_assignments SET status = ? WHERE task_id = ? AND user_id = ?",
        (status, tid, learner),
    )
    return tid


@pytest.fixture
def pair(db):
    w = make(db)
    teacher, kid = w.user("가온"), w.user("나래", timezone="Asia/Seoul")
    s = w.subject(teacher)
    w.member(s, teacher, "helper")
    w.member(s, kid, "learner")
    return w, s, teacher, kid


def run(w, tr, sender, **kw):
    return jobs.run(w.db, w.clock, tr, sender, **kw)


# --- the route -------------------------------------------------------------


def with_secret(settings, secret):
    return Settings(
        database_url=settings.database_url,
        turso_auth_token=None,
        session_secret="test-secret",
        invite_code="test-invite",
        cron_secret=secret,
    )


@pytest.mark.parametrize(
    ("secret", "header"),
    [
        ("s3cret", None),
        ("s3cret", "Bearer wrong"),
        ("s3cret", "s3cret"),
        (None, "Bearer s3cret"),
        (None, "Bearer "),
        (None, None),
    ],
)
def test_route_is_404_without_the_right_token(settings, fixed_clock, secret, header):
    client = TestClient(
        create_app(with_secret(settings, secret), clock=fixed_clock), raise_server_exceptions=False
    )
    headers = {"Authorization": header} if header is not None else {}
    assert client.post("/jobs/notify", headers=headers).status_code == 404


def test_route_with_the_token_runs(settings, fixed_clock):
    client = TestClient(
        create_app(with_secret(settings, "s3cret"), clock=fixed_clock),
        raise_server_exceptions=False,
    )
    r = client.post("/jobs/notify", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200
    assert r.json() == {"sent": 0}


def test_vercel_json_has_the_schedule_and_keeps_functions():
    data = json.loads((Path(__file__).parents[2] / "vercel.json").read_text())
    assert data["functions"] == {"app/asgi.py": {"excludeFiles": "{tests/**,docs/**,.venv/**}"}}
    assert "notify" in data["schedules"]
    assert "0 * * * *" in json.dumps(data["schedules"]["notify"])
    assert "/jobs/notify" in json.dumps(data["schedules"]["notify"])


# --- deadline --------------------------------------------------------------


def test_deadline_one_message_for_many_tasks_including_redo(pair, tr, sender):
    w, s, t, kid = pair
    due_task(w, s, t, kid)
    due_task(w, s, t, kid, status="redo", title="쓰기")
    due_task(w, s, t, kid, status="submitted", title="냈음")
    due_task(w, s, t, kid, due="2026-11-03", title="내일")
    assert run(w, tr, sender) == 1
    assert len(sender.calls) == 1
    endpoint, payload, ttl = sender.calls[0]
    assert endpoint.endswith("/나래")
    assert payload["title"] == "오늘까지인 할 일이 2개 있어요"
    assert payload["url"] == "/"
    assert ttl == 5 * 3600  # 19:00 to midnight


def test_deadline_window_edges(pair, tr, sender):
    w, s, t, kid = pair
    due_task(w, s, t, kid)
    for hour, minute, expect in [(8, 59, 0), (9, 0, 1)]:  # 17:59 and 18:00 in Seoul
        w.clock = FixedClock(datetime(2026, 11, 2, hour, minute, tzinfo=UTC))
        assert jobs.run(w.db, w.clock, tr, sender) == expect
    w.db.execute("DELETE FROM push_deadline_sent")
    w.clock = FixedClock(datetime(2026, 11, 2, 12, 59, tzinfo=UTC))  # 21:59
    assert jobs.run(w.db, w.clock, tr, sender) == 1
    w.db.execute("DELETE FROM push_deadline_sent")
    w.clock = FixedClock(datetime(2026, 11, 2, 13, 0, tzinfo=UTC))  # 22:00
    assert jobs.run(w.db, w.clock, tr, sender) == 0


def test_two_calls_at_the_same_time_send_once(pair, tr, sender):
    w, s, t, kid = pair
    due_task(w, s, t, kid)
    assert run(w, tr, sender) == 1
    assert run(w, tr, sender) == 0
    assert len(sender.calls) == 1


def test_missed_hour_is_sent_in_the_next_call(pair, tr, sender):
    w, s, t, kid = pair
    w.clock = FixedClock(datetime(2026, 11, 2, 8, 0, tzinfo=UTC))  # 17:00
    due_task(w, s, t, kid)
    assert jobs.run(w.db, w.clock, tr, sender) == 0
    w.clock = FixedClock(datetime(2026, 11, 2, 10, 0, tzinfo=UTC))
    assert jobs.run(w.db, w.clock, tr, sender) == 1


def test_two_time_zones_and_half_hour_zone(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 10, 0, tzinfo=UTC))
    t = w.user("가온")
    s = w.subject(t)
    w.member(s, t, "helper")
    kids = {
        "나래": "Asia/Seoul",  # 19:00 yes
        "다온": "America/New_York",  # 05:00 no
        "하람": "Asia/Kolkata",  # 15:30 no
        "보람": "Asia/Kathmandu",  # 15:45 no
        "새봄": "Australia/Adelaide",  # 20:30 yes
    }
    for name, tz in kids.items():
        uid = w.user(name, timezone=tz)
        w.member(s, uid, "learner")
        due_task(w, s, t, uid)
    sent = run(w, tr, sender)
    got = sorted(c[0].rsplit("/", 1)[1] for c in sender.calls)
    assert got == ["나래", "새봄"] and sent == 2


def test_half_hour_zone_boundary(db, tr, sender):
    # Kolkata is UTC+5:30: 12:29 UTC is 17:59 there.
    w = make(db, datetime(2026, 11, 2, 12, 29, tzinfo=UTC))
    t, kid = w.user("가온"), w.user("하람", timezone="Asia/Kolkata")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, kid, "learner")
    due_task(w, s, t, kid)
    assert jobs.run(w.db, w.clock, tr, sender) == 0
    w.clock = FixedClock(datetime(2026, 11, 2, 12, 30, tzinfo=UTC))
    assert jobs.run(w.db, w.clock, tr, sender) == 1


def test_deadline_uses_the_receivers_own_today(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 23, 0, tzinfo=UTC))  # Seoul 08:00 on the 3rd; LA 15:00
    t, kid = w.user("가온"), w.user("다온", timezone="Asia/Tokyo")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, kid, "learner")
    due_task(w, s, t, kid, due="2026-11-03")
    assert run(w, tr, sender) == 0  # Tokyo 08:00, before 18:00


def test_switched_off_left_and_archived_get_no_deadline(pair, tr, sender):
    w, s, t, kid = pair
    due_task(w, s, t, kid)
    w.pref_off(kid, "deadline")
    assert run(w, tr, sender) == 0
    w.db.execute("DELETE FROM push_prefs")
    w.leave(s, kid)
    assert run(w, tr, sender) == 0
    w.db.execute("UPDATE subject_members SET left_at = NULL")
    w.archive(s)
    assert run(w, tr, sender) == 0


def test_nothing_to_send_costs_few_queries(pair, tr, sender):
    w, s, t, kid = pair

    class Counting:
        def __init__(self, db):
            self.db, self.n = db, 0

        def execute(self, sql, params=()):
            self.n += 1
            return self.db.execute(sql, params)

        def batch(self, statements):
            return self.db.batch(statements)

    db = Counting(w.db)
    assert jobs.run(db, w.clock, tr, sender) == 0
    assert db.n <= 3
    w.db.execute("DELETE FROM push_devices")
    db.n = 0
    jobs.run(db, w.clock, tr, sender)
    assert db.n == 1


def test_no_sender_does_nothing(pair, tr):
    w, s, t, kid = pair
    due_task(w, s, t, kid)
    assert jobs.run(w.db, w.clock, tr, None) == 0
    assert w.db.execute("SELECT * FROM push_deadline_sent").rows == []


def test_out_of_time_leaves_the_day_untaken(pair, tr, sender):
    w, s, t, kid = pair
    due_task(w, s, t, kid)
    ticks = iter([0.0, 21.0, 21.0, 21.0])
    assert jobs.run(w.db, w.clock, tr, sender, monotonic=lambda: next(ticks)) == 0
    assert w.db.execute("SELECT * FROM push_deadline_sent").rows == []
    assert run(w, tr, sender) == 1


# --- held back at night ----------------------------------------------------


def hold(w, user, kind, subject, task, comment=None, goal=None, actor=None):
    w.db.execute(
        "INSERT INTO push_pending (user_id, kind, subject_id, task_id, comment_id, goal_id,"
        " actor_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'x')",
        (user, kind, subject, task, comment, goal, actor),
    )


def add_goal(w, subject, creator):
    return w.db.execute(
        "INSERT INTO subject_goals (subject_id, text, created_by, created_at)"
        " VALUES (?, '책 끝내기', ?, 'x') RETURNING id",
        (subject, creator),
    ).rows[0]["id"]


def test_pending_one_goes_as_it_is_and_is_cleared(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 23, 0, tzinfo=UTC))  # 08:00 next day in Seoul
    t, kid = w.user("가온"), w.user("나래")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, kid, "learner")
    task = w.task(s, t, [kid], title="읽기")
    hold(w, kid, "new_task", s, task, actor=t)
    assert run(w, tr, sender) == 1
    assert sender.calls[0][1]["title"] == "가온님이 할 일을 추가했어요"
    assert sender.calls[0][1]["url"] == f"/subjects/{s}/tasks/{task}"
    assert sender.calls[0][2] == 86400
    assert w.db.execute("SELECT * FROM push_pending").rows == []


def test_pending_before_eight_stays(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 22, 59, tzinfo=UTC))  # 07:59
    t, kid = w.user("가온"), w.user("나래")
    s = w.subject(t)
    w.member(s, kid, "learner")
    hold(w, kid, "new_task", s, w.task(s, t, [kid]))
    assert run(w, tr, sender) == 0
    assert len(w.db.execute("SELECT * FROM push_pending").rows) == 1


def test_pending_many_are_combined_and_deleted_ones_are_not_counted(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 23, 0, tzinfo=UTC))
    t, kid = w.user("가온"), w.user("나래")
    s, other = w.subject(t), w.subject(t, name="수학")
    w.member(s, t, "helper")
    w.member(s, kid, "learner")
    w.member(other, kid, "learner")
    a, b, gone, left = (w.task(s, t, [kid]) for _ in range(4))
    left = w.task(other, t, [kid])
    comment = w.comment(a, t)
    gone_comment = w.comment(a, t)
    hold(w, kid, "new_task", s, a)
    hold(w, kid, "new_task", s, b)
    hold(w, kid, "new_task", s, gone)
    hold(w, kid, "comment", s, a, comment)
    hold(w, kid, "comment", s, a, gone_comment)
    hold(w, kid, "new_task", other, left)
    w.db.execute("DELETE FROM task_assignments WHERE task_id = ?", (gone,))
    w.db.execute("DELETE FROM tasks WHERE id = ?", (gone,))
    w.db.execute("DELETE FROM task_comments WHERE id = ?", (gone_comment,))
    w.leave(other, kid)
    assert run(w, tr, sender) == 1
    assert len(sender.calls) == 1
    assert sender.calls[0][1]["title"] == "밤사이 알림이 3개 있어요"
    assert sender.calls[0][1]["url"] == "/"
    assert w.db.execute("SELECT * FROM push_pending").rows == []


def test_pending_all_deleted_sends_nothing(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 23, 0, tzinfo=UTC))
    t, kid = w.user("가온"), w.user("나래")
    s = w.subject(t)
    w.member(s, kid, "learner")
    hold(w, kid, "new_task", s, 999)
    assert run(w, tr, sender) == 0
    assert w.db.execute("SELECT * FROM push_pending").rows == []


def test_pending_of_a_kind_switched_off_since_is_not_sent(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 23, 0, tzinfo=UTC))
    t, kid = w.user("가온"), w.user("나래")
    s = w.subject(t)
    w.member(s, kid, "learner")
    task = w.task(s, t, [kid])
    hold(w, kid, "new_task", s, task)
    hold(w, kid, "comment", s, task, w.comment(task, t))
    w.db.execute(
        "INSERT INTO push_prefs (user_id, kind, enabled) VALUES (?, 'new_task', 0)", (kid,)
    )
    assert run(w, tr, sender) == 1
    assert sender.calls[0][1]["kind"] == "comment"
    assert w.db.execute("SELECT * FROM push_pending").rows == []


def test_pending_of_a_user_without_devices_is_dropped(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 23, 0, tzinfo=UTC))
    t, kid, other = w.user("가온"), w.user("나래"), w.user("다온")
    s = w.subject(t)
    w.member(s, kid, "learner")
    w.member(s, other, "learner")
    task = w.task(s, t, [kid, other])
    hold(w, kid, "new_task", s, task)
    hold(w, other, "new_task", s, task)
    w.db.execute("DELETE FROM push_devices WHERE user_id = ?", (kid,))
    assert run(w, tr, sender) == 1
    assert w.db.execute("SELECT * FROM push_pending").rows == []


# --- concurrency and failure -----------------------------------------------


def test_two_threads_send_one_message_per_person(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 10, 0, tzinfo=UTC))
    t = w.user("가온")
    s = w.subject(t)
    w.member(s, t, "helper")
    for name in ("나래", "다온", "하람"):
        kid = w.user(name)
        w.member(s, kid, "learner")
        due_task(w, s, t, kid)
    barrier = threading.Barrier(2)

    def go():
        barrier.wait()
        jobs.run(w.db, w.clock, tr, sender)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sorted(c[0] for c in sender.calls) == sorted(set(c[0] for c in sender.calls))
    assert len(sender.calls) == 3


def test_two_threads_pending_sent_once(db, tr, sender):
    w = make(db, datetime(2026, 11, 2, 23, 0, tzinfo=UTC))
    t, kid = w.user("가온"), w.user("나래")
    s = w.subject(t)
    w.member(s, kid, "learner")
    for _ in range(3):
        hold(w, kid, "new_task", s, w.task(s, t, [kid]))
    barrier = threading.Barrier(2)

    def go():
        barrier.wait()
        jobs.run(w.db, w.clock, tr, sender)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(sender.calls) == 1


def test_a_failing_send_does_not_stop_the_others(db, tr):
    class Flaky(LockedRecorder):
        def send(self, subscription, payload, ttl=86400):
            if subscription.endpoint.endswith("/나래"):
                raise RuntimeError("boom")
            return super().send(subscription, payload, ttl)

    sender = Flaky()
    w = make(db)
    t = w.user("가온")
    s = w.subject(t)
    w.member(s, t, "helper")
    for name in ("나래", "다온"):
        kid = w.user(name)
        w.member(s, kid, "learner")
        due_task(w, s, t, kid)
    run(w, tr, sender)
    assert [c[0].rsplit("/", 1)[1] for c in sender.calls] == ["다온"]
    # The failed one is not sent again.
    run(w, tr, sender)
    assert len(sender.calls) == 1


def morning_world(db):
    w = make(db, datetime(2026, 11, 2, 23, 0, tzinfo=UTC))
    t, kid = w.user("가온"), w.user("나래")
    s = w.subject(t)
    w.member(s, t, "helper")
    w.member(s, kid, "learner")
    return w, t, kid, s


def test_pending_redo_and_question_keep_who_did_it(db, tr, sender):
    w, t, kid, s = morning_world(db)
    task = w.task(s, t, [kid])
    hold(w, kid, "redo", s, task, actor=t)
    assert run(w, tr, sender) == 1
    assert sender.calls[0][1]["title"] == tr.t("ko", "push.notify.redo", name="가온")
    sender.calls.clear()
    hold(w, kid, "question", s, task, w.comment(task, t), actor=t)
    assert run(w, tr, sender) == 1
    call = sender.calls[0][1]
    assert call["title"] == tr.t("ko", "push.notify.question", name="가온")
    assert call["url"] == f"/subjects/{s}/tasks/{task}"


def test_pending_name_stays_when_the_sender_left_the_subject(db, tr, sender):
    w, t, kid, s = morning_world(db)
    hold(w, kid, "new_task", s, w.task(s, t, [kid]), actor=t)
    w.leave(s, t)
    assert run(w, tr, sender) == 1
    assert sender.calls[0][1]["title"] == "가온님이 할 일을 추가했어요"


def test_pending_goal_alone_and_among_many(db, tr, sender):
    w, t, kid, s = morning_world(db)
    goal = add_goal(w, s, t)
    hold(w, t, "to_review", s, None, goal=goal, actor=kid)
    assert run(w, tr, sender) == 1
    call = sender.calls[0][1]
    assert call["title"] == tr.t("ko", "push.notify.to_review", name="나래")
    assert call["url"] == f"/subjects/{s}/goals/{goal}/achievement"
    sender.calls.clear()
    hold(w, t, "to_review", s, None, goal=goal, actor=kid)
    hold(w, t, "to_review", s, None, goal=goal, actor=kid)
    hold(w, t, "to_review", s, None, goal=999, actor=kid)
    assert run(w, tr, sender) == 1
    assert sender.calls[0][1]["title"] == "밤사이 알림이 2개 있어요"


def test_pending_redo_follows_the_reviewed_switch(db, tr, sender):
    w, t, kid, s = morning_world(db)
    task = w.task(s, t, [kid])
    hold(w, kid, "redo", s, task, actor=t)
    hold(w, kid, "question", s, task, w.comment(task, t), actor=t)
    w.db.execute(
        "INSERT INTO push_prefs (user_id, kind, enabled) VALUES (?, 'reviewed', 0)", (kid,)
    )
    assert run(w, tr, sender) == 1
    assert [c[1]["kind"] for c in sender.calls] == ["question"]


def test_vercel_schedules_follow_the_schema_and_point_at_a_post_route(settings):
    data = json.loads((Path(__file__).parents[2] / "vercel.json").read_text())
    allowed = {
        "schedule",
        "timezone",
        "jitter",
        "path",
        "requestMethod",
        "function",
        "service",
        "topic",
    }
    routes = []
    for r in create_app(settings).routes:
        routes.extend(r.original_router.routes if hasattr(r, "original_router") else [r])
    post_paths = {r.path for r in routes if "POST" in (getattr(r, "methods", None) or set())}
    assert data["schedules"]
    for entry in data["schedules"].values():
        assert set(entry) <= allowed
        assert entry["schedule"]
        assert entry["path"].startswith("/")
        assert entry.get("requestMethod", "POST") == "POST"
        assert entry["path"] in post_paths
