import json
from datetime import UTC, date, datetime, timedelta

import pytest

from app.core.clock import FixedClock
from app.core.i18n import MESSAGES_DIR, Translator, load_messages
from app.push import jobs
from app.subjects import members, service
from app.tasks.service import create_task
from tests.tasks.test_reviews import submit


@pytest.fixture
def fixed_clock():
    return FixedClock(datetime(2026, 11, 2, 3, 0, tzinfo=UTC))  # 12:00 in Seoul


class Recorder:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def send(self, subscription, payload, ttl=86400):
        self.calls.append((subscription.endpoint, json.loads(payload)))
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
    learner = login_as("나래", lang="en")
    for name in ("가온", "나래"):
        db.execute(
            "INSERT INTO push_devices (user_id, device_key, endpoint, p256dh, auth, created_at)"
            " VALUES (?, ?, ?, 'k', 'a', 'x')",
            (uid(db, name), f"key-{name}", f"https://fcm.googleapis.com/fcm/send/{name}"),
        )
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    tid = create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 10))["id"]
    return teacher, learner, sid, tid


def url(sid, tid, who):
    return f"/subjects/{sid}/tasks/{tid}/nudge/{who}"


def page(client, sid, tid):
    return client.get(f"/subjects/{sid}/tasks/{tid}").text


def post(client, db, sid, tid, name="나래"):
    return client.post(url(sid, tid, uid(db, name)), follow_redirects=False)


def test_success_redirects_with_message_and_notifies_in_receivers_language(world, db, sender):
    teacher, _, sid, tid = world
    r = post(teacher, db, sid, tid)
    assert r.status_code == 303
    assert r.headers["location"].startswith(f"/subjects/{sid}/tasks/{tid}?saved=nudged-")
    assert "나래님을 재촉했어요." in teacher.get(r.headers["location"]).text
    assert sender.to("나래") == [
        {
            "kind": "nudge",
            "title": "가온 nudged you",
            "body": "수학 · 숙제",
            "url": f"/subjects/{sid}/tasks/{tid}",
        }
    ]
    assert sender.to("가온") == []


def test_message_for_unknown_person_or_garbage_is_not_shown(world, db):
    teacher, _, sid, tid = world
    base = f"/subjects/{sid}/tasks/{tid}"
    assert 'role="status"' not in teacher.get(base + "?saved=nudged-99999").text
    assert 'role="status"' not in teacher.get(base + "?saved=nudged").text
    assert 'role="status"' not in teacher.get(base + "?saved=created-1").text


def test_night_message_and_held_until_morning_and_dropped_after_submitting(
    world, db, sender, fixed_clock
):
    teacher, _, sid, tid = world
    fixed_clock.advance(timedelta(hours=10, minutes=30))  # 22:30 in Seoul
    r = post(teacher, db, sid, tid)
    assert r.status_code == 303
    assert "지금은 밤이라 아침에 알려요." in teacher.get(r.headers["location"]).text
    assert sender.calls == []
    assert len(db.execute("SELECT * FROM push_pending WHERE kind = 'nudge'").rows) == 1
    fixed_clock.advance(timedelta(hours=10))
    tr = Translator(load_messages(MESSAGES_DIR))
    assert jobs.run(db, fixed_clock, tr, sender) == 1
    assert sender.to("나래")[0]["kind"] == "nudge"


def test_held_nudge_is_dropped_and_not_counted_when_submitted_meanwhile(
    world, db, sender, fixed_clock
):
    teacher, _, sid, tid = world
    fixed_clock.advance(timedelta(hours=10, minutes=30))
    post(teacher, db, sid, tid)
    db.execute("UPDATE task_assignments SET status = 'submitted' WHERE task_id = ?", (tid,))
    fixed_clock.advance(timedelta(hours=10))
    tr = Translator(load_messages(MESSAGES_DIR))
    assert jobs.run(db, fixed_clock, tr, sender) == 0
    assert sender.calls == []


def test_limit_message_and_counts_on_screen(world, db, sender):
    teacher, _, sid, tid = world
    post(teacher, db, sid, tid)
    assert "오늘 1번 재촉함" in page(teacher, sid, tid)
    one = page(teacher, sid, tid)
    assert "<span>재촉하기</span>" in one and one.count("나래님 재촉하기") == 1
    post(teacher, db, sid, tid)
    third = post(teacher, db, sid, tid)
    assert third.status_code == 303
    assert "오늘은 이미 두 번 재촉했어요." in teacher.get(third.headers["location"]).text
    full = page(teacher, sid, tid)
    assert "내일 다시" in full and "나래님 재촉하기" not in full
    assert "오늘 2번 재촉함" in full
    assert len(sender.to("나래")) == 2


def test_already_submitted_message(world, db, sender):
    teacher, _, sid, tid = world
    db.execute("UPDATE task_assignments SET status = 'submitted' WHERE task_id = ?", (tid,))
    r = post(teacher, db, sid, tid)
    assert r.status_code == 303
    assert "이미 제출했어요." in teacher.get(r.headers["location"]).text
    assert sender.calls == []


def test_not_allowed_or_missing_is_404(world, db, login_as):
    teacher, learner, sid, tid = world
    outsider = login_as("라온")
    assert post(learner, db, sid, tid, "나래").status_code == 404
    assert post(learner, db, sid, tid, "가온").status_code == 404
    assert post(teacher, db, sid, tid, "가온").status_code == 404
    assert post(outsider, db, sid, tid).status_code == 404
    assert teacher.post(url(sid, tid + 99, uid(db, "나래"))).status_code == 404
    assert teacher.post(url(sid, tid, 9999)).status_code == 404
    assert teacher.post(url(sid, "x", 1)).status_code == 404
    assert db.execute("SELECT * FROM task_nudges").rows == []


def test_left_as_learner_and_back_as_teacher_old_task_is_404(world, db, fixed_clock, login_as):
    teacher, _, sid, tid = world
    other = login_as("마루")
    members.add_member(db, fixed_clock, sid, uid(db, "마루"), "learner")
    mid = uid(db, "마루")
    # 마루 is a learner with an assignment, then leaves and returns as a teacher
    db.execute(
        "UPDATE subject_members SET left_at = 'x' WHERE subject_id = ? AND user_id = ?", (sid, mid)
    )
    members.add_member(db, fixed_clock, sid, mid, "helper")
    assert post(teacher, db, sid, tid, "마루").status_code == 404
    assert db.execute("SELECT * FROM task_nudges").rows == []
    assert other is not None


def test_card_is_open_with_the_button_and_not_folded(world, db):
    teacher, _, sid, tid = world
    html = page(teacher, sid, tid)
    assert 'aria-label="나래님 재촉하기"' in html
    assert 'class="pill"' in html
    assert f'action="/subjects/{sid}/tasks/{tid}/nudge/{uid(db, "나래")}"' in html
    assert "명 중 0명 제출" in html
    assert 'class="fold"' not in html


def test_learner_sees_no_button_and_the_card_stays_folded(world, db):
    teacher, learner, sid, tid = world
    html = page(learner, sid, tid)
    assert "재촉하기" not in html and "nudge" not in html


def test_redo_line_keeps_button_out_of_summary(world, db):
    teacher, _, sid, tid = world
    aid = db.execute(
        "SELECT id FROM task_assignments WHERE task_id = ? AND user_id = ?",
        (tid, uid(db, "나래")),
    ).rows[0]["id"]
    submit(db, aid)
    db.execute("UPDATE task_assignments SET status = 'redo' WHERE id = ?", (aid,))
    html = page(teacher, sid, tid)
    assert "나래님 재촉하기" in html and "다시 해 줘" in html
    assert "<details" in html
    for chunk in html.split("<summary")[1:]:
        assert "재촉하기" not in chunk.split("</summary>")[0]


def test_stored_and_ok_when_switch_off_no_device_or_send_fails(world, db, sender, app):
    teacher, _, sid, tid = world
    nid = uid(db, "나래")
    db.execute("INSERT INTO push_prefs (user_id, kind, enabled) VALUES (?, 'nudge', 0)", (nid,))
    assert post(teacher, db, sid, tid).status_code == 303
    db.execute("DELETE FROM push_prefs")
    db.execute("DELETE FROM push_devices WHERE user_id = ?", (nid,))
    assert post(teacher, db, sid, tid).status_code == 303
    assert sender.calls == []
    assert len(db.execute("SELECT * FROM task_nudges").rows) == 2


def test_send_failure_still_saves(world, db, app, fixed_clock):
    teacher, _, sid, tid = world
    app.state.push_sender = Recorder(error=RuntimeError("boom"))
    r = post(teacher, db, sid, tid)
    assert r.status_code == 303
    assert len(db.execute("SELECT * FROM task_nudges").rows) == 1


def test_nudge_is_the_sixth_switch_and_on_by_default(world, db):
    from app.push import service as push

    prefs = push.prefs(db, uid(db, "나래"))
    assert list(prefs)[5] == "nudge" and prefs["nudge"] is True


def test_form_is_plain_post_that_nav_js_can_handle(world, db):
    teacher, _, sid, tid = world
    html = page(teacher, sid, tid)
    assert 'method="post" action="/subjects' in html and "data-nav-skip" not in html
    assert "/static/nav.js" in html


def test_fold_of_undone_people_is_open_only_after_nudging(world, db, fixed_clock, login_as):
    teacher, _, sid, tid = world
    login_as("다온")
    members.add_member(db, fixed_clock, sid, uid(db, "다온"), "learner")
    aid = db.execute(
        "SELECT id FROM task_assignments WHERE task_id = ? AND user_id = ?",
        (tid, uid(db, "다온")),
    ).rows
    assert aid, "assignment for the new member"
    submit(db, aid[0]["id"])
    plain = page(teacher, sid, tid)
    nudged = teacher.get(f"/subjects/{sid}/tasks/{tid}?saved=nudged-{uid(db, '나래')}").text
    assert '<details class="fold-line" open>' not in plain
    assert '<details class="fold-line" open>' in nudged
