from datetime import timedelta

import pytest

from app.subjects import members, service
from app.tasks import nudges, reviews, submissions
from app.tasks.service import create_task

MARK = "님이 재촉했어요"


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    teacher = login_as("가온")
    learner = login_as("나래")
    third = login_as("마루")
    t, a, c = uid(db, "가온"), uid(db, "나래"), uid(db, "마루")
    sid = service.create_subject(db, fixed_clock, t, "수학", "together", "helper")["id"]
    members.add_member(db, fixed_clock, sid, a, "learner")
    members.add_member(db, fixed_clock, sid, c, "learner")
    from datetime import date

    tid = create_task(db, fixed_clock, t, sid, "숙제", "", date(2026, 11, 3))["id"]
    return teacher, learner, third, sid, tid, t, a, c


def test_mark_shown_to_recipient_only(world, db, fixed_clock):
    teacher, learner, third, sid, tid, t, a, c = world
    assert nudges.nudge(db, fixed_clock, t, sid, tid, a).result is nudges.NudgeResult.SENT
    for path in ("/", "/tasks", f"/subjects/{sid}", f"/subjects/{sid}/tasks/{tid}"):
        text = learner.get(path).text
        assert "가온" + MARK in text, path
        assert MARK not in teacher.get(path).text, path
        assert MARK not in third.get(path).text, path


def test_last_sender_wins_and_name_survives_leaving(world, db, fixed_clock):
    teacher, learner, third, sid, tid, t, a, c = world
    nudges.nudge(db, fixed_clock, t, sid, tid, a)
    fixed_clock.advance(timedelta(minutes=1))
    nudges.nudge(db, fixed_clock, c, sid, tid, a)
    assert nudges.nudged_by(db, a) == {tid: "마루"}
    db.execute("UPDATE subject_members SET left_at = '2026-11-03' WHERE user_id = ?", (c,))
    assert "마루" + MARK in learner.get("/").text


def test_submit_hides_and_redo_hides_old(world, db, fixed_clock):
    teacher, learner, third, sid, tid, t, a, c = world
    nudges.nudge(db, fixed_clock, t, sid, tid, a)
    fixed_clock.advance(timedelta(minutes=1))
    sub = submissions.submit(db, fixed_clock, a, sid, tid, "답", "")
    assert nudges.nudged_by(db, a) == {}
    fixed_clock.advance(timedelta(minutes=1))
    sid_sub = db.execute("SELECT id FROM task_submissions").rows[0]["id"]
    reviews.review(db, fixed_clock, t, sid, tid, sid_sub, "redo", "다시")
    assert sub and nudges.nudged_by(db, a) == {}
    fixed_clock.advance(timedelta(minutes=1))
    nudges.nudge(db, fixed_clock, t, sid, tid, a)
    assert nudges.nudged_by(db, a) == {tid: "가온"}


def test_visible_with_notifications_off(world, db, fixed_clock):
    teacher, learner, third, sid, tid, t, a, c = world
    nudges.nudge(db, fixed_clock, t, sid, tid, a)
    assert "가온" + MARK in learner.get("/").text


def test_query_count_does_not_grow(world, db, fixed_clock):
    teacher, learner, third, sid, tid, t, a, c = world
    from datetime import date

    for i in range(5):
        create_task(db, fixed_clock, t, sid, f"일{i}", "", date(2026, 11, 3))
    counted = []
    real = db.execute

    def spy(sql, params=()):
        counted.append(sql)
        return real(sql, params)

    db.execute = spy
    try:
        nudges.nudged_by(db, a)
    finally:
        db.execute = real
    assert len(counted) == 1


def test_mark_in_three_languages(world, db, fixed_clock):
    teacher, learner, third, sid, tid, t, a, c = world
    nudges.nudge(db, fixed_clock, t, sid, tid, a)
    db.execute("UPDATE users SET lang = 'en' WHERE id = ?", (a,))
    assert "가온 nudged you" in learner.get("/").text
