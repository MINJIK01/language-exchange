import json
import time
from datetime import UTC, date, datetime

import pytest

from app.core.clock import FixedClock
from app.subjects import members, service
from app.tasks.service import create_task


@pytest.fixture
def fixed_clock():
    return FixedClock(datetime(2026, 11, 2, 3, 0, tzinfo=UTC))  # 12:00 in Seoul


class Recorder:
    def __init__(self, delay=0.0, error=None):
        self.calls, self.delay, self.error = [], delay, error

    def send(self, subscription, payload, ttl=86400):
        self.calls.append((subscription.endpoint, json.loads(payload)))
        if self.delay:
            time.sleep(self.delay)
        if self.error:
            raise self.error
        return 201

    def to(self, name):
        return [p for e, p in self.calls if e.endswith("/" + name)]


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def sender(app):
    app.state.push_sender = Recorder()
    return app.state.push_sender


@pytest.fixture
def world(login_as, db, fixed_clock, sender):
    teacher = login_as("가온")
    learner = login_as("나래")
    for name in ("가온", "나래"):
        db.execute(
            "INSERT INTO push_devices (user_id, device_key, endpoint, p256dh, auth, created_at)"
            " VALUES (?, ?, ?, 'k', 'a', 'x')",
            (uid(db, name), f"key-{name}", f"https://fcm.googleapis.com/fcm/send/{name}"),
        )
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    return teacher, learner, sid


def _task(db, clock, sid):
    return create_task(db, clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 10))["id"]


def _submit(learner, sid, tid):
    return learner.post(
        f"/subjects/{sid}/tasks/{tid}/submit", data={"body": "했어요"}, follow_redirects=False
    )


def _submission(db, tid):
    return db.execute(
        "SELECT s.id FROM task_submissions s JOIN task_assignments a ON a.id = s.assignment_id"
        " WHERE a.task_id = ?",
        (tid,),
    ).rows[0]["id"]


def test_create_notifies_learner_with_task_url(world, sender, db):
    teacher, _, sid = world
    r = teacher.post(
        f"/subjects/{sid}/tasks/new",
        data={"title": "숙제", "due_date": "2026-11-10"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    tid = db.execute("SELECT MAX(id) AS i FROM tasks").rows[0]["i"]
    assert [p["url"] for p in sender.to("나래")] == [f"/subjects/{sid}/tasks/{tid}"]
    assert sender.to("가온") == []


def test_invalid_create_and_repeat_send_nothing(world, sender):
    teacher, _, sid = world
    teacher.post(f"/subjects/{sid}/tasks/new", data={"title": ""})
    data = {"title": "읽기", "repeat": "1", "weekdays": ["0", "2"], "start_date": "2026-11-04"}
    r = teacher.post(f"/subjects/{sid}/tasks/new", data=data, follow_redirects=False)
    assert r.status_code == 303
    assert sender.calls == []


def test_submit_review_and_redo_notify(world, sender, db, fixed_clock):
    teacher, learner, sid = world
    tid = _task(db, fixed_clock, sid)
    assert _submit(learner, sid, tid).status_code == 303
    assert [p["url"] for p in sender.to("가온")] == [f"/subjects/{sid}/tasks/{tid}"]
    sub = _submission(db, tid)
    base = f"/subjects/{sid}/tasks/{tid}/submissions/{sub}"
    r = teacher.post(f"{base}/approve", follow_redirects=False)
    assert r.status_code == 303
    assert [p["kind"] for p in sender.to("나래")] == ["reviewed"]
    again = teacher.post(f"{base}/approve", follow_redirects=False)
    assert again.status_code == 409
    assert len(sender.to("나래")) == 1


def test_redo_notifies_submitter(world, sender, db, fixed_clock):
    teacher, learner, sid = world
    tid = _task(db, fixed_clock, sid)
    _submit(learner, sid, tid)
    sub = _submission(db, tid)
    r = teacher.post(
        f"/subjects/{sid}/tasks/{tid}/submissions/{sub}/redo",
        data={"comment": "다시"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert [p["kind"] for p in sender.to("나래")] == ["redo"]
    assert sender.to("나래")[0]["title"] == "가온님이 다시 해 달라고 했어요"


def test_question_follows_the_comment_switch(world, sender, db, fixed_clock):
    teacher, _, sid = world
    tid = create_task(db, fixed_clock, uid(db, "나래"), sid, "숙제", "", date(2026, 11, 10))["id"]
    db.execute(
        "INSERT INTO push_prefs (user_id, kind, enabled) VALUES (?, 'comment', 0)",
        (uid(db, "나래"),),
    )
    path = f"/subjects/{sid}/tasks/{tid}/question"
    assert teacher.post(path, data={"question": "왜?"}, follow_redirects=False).status_code == 303
    assert sender.calls == []


def test_comment_notifies_with_anchor(world, sender, db, fixed_clock):
    teacher, learner, sid = world
    tid = _task(db, fixed_clock, sid)
    r = learner.post(
        f"/subjects/{sid}/tasks/{tid}/comments", data={"body": "질문"}, follow_redirects=False
    )
    assert r.status_code == 303
    assert [p["url"] for p in sender.to("가온")] == [
        f"/subjects/{sid}/tasks/{tid}?open=comments#comments"
    ]
    assert sender.to("나래") == []


def test_question_attach_notifies_but_clear_and_delete_do_not(world, sender, db, fixed_clock):
    teacher, _, sid = world
    tid = create_task(db, fixed_clock, uid(db, "나래"), sid, "숙제", "", date(2026, 11, 10))["id"]
    path = f"/subjects/{sid}/tasks/{tid}/question"
    assert teacher.post(path, data={"question": "왜?"}, follow_redirects=False).status_code == 303
    assert len(sender.to("나래")) == 1
    assert sender.to("나래")[0]["kind"] == "question"
    teacher.post(path, data={"question": "왜?"}, follow_redirects=False)
    teacher.post(path, data={"question": ""}, follow_redirects=False)
    assert len(sender.to("나래")) == 1
    other = create_task(db, fixed_clock, uid(db, "나래"), sid, "둘", "", date(2026, 11, 10))["id"]
    teacher.post(f"/subjects/{sid}/tasks/{other}/delete", follow_redirects=False)
    assert len(sender.to("나래")) == 1


@pytest.mark.parametrize(
    "make", [lambda: Recorder(error=RuntimeError("x")), lambda: Recorder(delay=5)]
)
def test_failing_or_slow_sender_keeps_requests_ok(world, app, db, fixed_clock, make):
    teacher, learner, sid = world
    app.state.push_sender = make()
    tid = _task(db, fixed_clock, sid)
    assert _submit(learner, sid, tid).status_code == 303
    r = learner.post(
        f"/subjects/{sid}/tasks/{tid}/comments", data={"body": "질문"}, follow_redirects=False
    )
    assert r.status_code == 303


def test_sender_that_raises_in_notify_keeps_request_ok(world, app, db, fixed_clock, monkeypatch):
    teacher, learner, sid = world

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr("app.push.notify.notify_submitted", boom)
    tid = _task(db, fixed_clock, sid)
    assert _submit(learner, sid, tid).status_code == 303


def test_without_key_nothing_is_sent_and_responses_match(world, app, db, fixed_clock):
    teacher, learner, sid = world
    app.state.push_sender = None
    tid = _task(db, fixed_clock, sid)
    r = _submit(learner, sid, tid)
    assert r.status_code == 303
    assert r.headers["location"] == f"/subjects/{sid}/tasks/{tid}?saved=submitted"


def test_question_that_normalizes_to_the_saved_one_sends_nothing(world, sender, db, fixed_clock):
    teacher, _, sid = world
    tid = create_task(db, fixed_clock, uid(db, "나래"), sid, "숙제", "", date(2026, 11, 10))["id"]
    path = f"/subjects/{sid}/tasks/{tid}/question"
    teacher.post(path, data={"question": "왜 그래?"}, follow_redirects=False)
    teacher.post(path, data={"question": "왜  그래?"}, follow_redirects=False)
    assert len(sender.to("나래")) == 1


def _goal(teacher, db, sid):
    teacher.post(
        f"/subjects/{sid}/goal",
        data={"mode": "edit", "goal_text": "책 끝내기"},
        follow_redirects=False,
    )
    return db.execute("SELECT MAX(id) AS i FROM subject_goals").rows[0]["i"]


def test_goal_achievement_submit_and_review_notify(world, sender, db):
    teacher, learner, sid = world
    gid = _goal(teacher, db, sid)
    url = f"/subjects/{sid}/goals/{gid}/achievement"
    assert (
        learner.post(url, data={"body": "다 읽었어요"}, follow_redirects=False).status_code == 303
    )
    assert [(p["kind"], p["url"]) for p in sender.to("가온")] == [("to_review", url)]
    assert sender.to("나래") == []
    sub = db.execute("SELECT MAX(id) AS i FROM goal_achievement_submissions").rows[0]["i"]
    base = f"/subjects/{sid}/goals/{gid}/achievements/{sub}"
    assert teacher.post(f"{base}/approve", follow_redirects=False).status_code == 303
    assert [(p["kind"], p["url"]) for p in sender.to("나래")] == [("reviewed", url)]
    assert teacher.post(f"{base}/approve", follow_redirects=False).status_code == 409
    assert len(sender.to("나래")) == 1


def test_goal_redo_notifies_and_failing_sender_keeps_it_ok(world, app, sender, db):
    teacher, learner, sid = world
    gid = _goal(teacher, db, sid)
    url = f"/subjects/{sid}/goals/{gid}/achievement"
    app.state.push_sender = Recorder(error=RuntimeError("x"))
    assert learner.post(url, data={"body": "했어요"}, follow_redirects=False).status_code == 303
    sub = db.execute("SELECT MAX(id) AS i FROM goal_achievement_submissions").rows[0]["i"]
    r = teacher.post(
        f"/subjects/{sid}/goals/{gid}/achievements/{sub}/redo",
        data={"comment": "다시"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert [p["title"] for p in app.state.push_sender.to("나래")] == [
        "가온님이 다시 해 달라고 했어요"
    ]


def test_goal_notifications_without_key_send_nothing(world, app, db):
    teacher, learner, sid = world
    app.state.push_sender = None
    gid = _goal(teacher, db, sid)
    url = f"/subjects/{sid}/goals/{gid}/achievement"
    assert learner.post(url, data={"body": "했어요"}, follow_redirects=False).status_code == 303
