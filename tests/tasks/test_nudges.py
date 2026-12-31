from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from app.auth import service as auth
from app.subjects import members, service
from app.tasks import nudges
from app.tasks.nudges import NudgeResult as R
from app.tasks.service import create_task


def mk(db, clock, name, tz="Asia/Seoul"):
    return auth.create_user(db, clock, name, "password1", timezone=tz)["id"]


def subject(db, clock, kind, owner, role, others):
    sid = service.create_subject(db, clock, owner, "수학", kind, role)["id"]
    for uid, r in others:
        members.add_member(db, clock, sid, uid, r)
    return sid


def task(db, clock, owner, sid, title="숙제"):
    return create_task(db, clock, owner, sid, title, "", date(2026, 11, 10))["id"]


def set_status(db, tid, uid, status):
    db.execute(
        "UPDATE task_assignments SET status = ? WHERE task_id = ? AND user_id = ?",
        (status, tid, uid),
    )


@pytest.fixture
def learn(db, fixed_clock):
    teacher, a, b = (mk(db, fixed_clock, n) for n in ("가온", "나래", "마루"))
    sid = subject(db, fixed_clock, "learn", teacher, "helper", [(a, "learner"), (b, "learner")])
    return db, fixed_clock, sid, task(db, fixed_clock, teacher, sid), teacher, a, b


def test_learn_teacher_may_nudge_learner_only(learn):
    db, clock, sid, tid, teacher, a, b = learn
    assert nudges.nudgeable_user_ids(db, teacher, sid, tid) == {a, b}
    assert nudges.nudgeable_user_ids(db, a, sid, tid) == set()
    assert nudges.nudge(db, clock, a, sid, tid, b).result is R.NOT_FOUND
    assert nudges.nudge(db, clock, teacher, sid, tid, teacher).result is R.NOT_FOUND
    assert nudges.nudge(db, clock, teacher, sid, tid, a).result is R.SENT


def test_solo_supervisor(db, fixed_clock):
    me, boss = mk(db, fixed_clock, "가온"), mk(db, fixed_clock, "나래")
    sid = subject(db, fixed_clock, "solo", me, "learner", [(boss, "helper")])
    tid = task(db, fixed_clock, me, sid)
    assert nudges.nudge(db, fixed_clock, boss, sid, tid, me).result is R.SENT
    assert nudges.nudge(db, fixed_clock, me, sid, tid, me).result is R.NOT_FOUND


def test_no_teacher_anyone_may(db, fixed_clock):
    a, b = mk(db, fixed_clock, "가온"), mk(db, fixed_clock, "나래")
    sid = subject(db, fixed_clock, "solo", a, "learner", [])
    members.add_member(db, fixed_clock, sid, b, "learner")
    tid = task(db, fixed_clock, a, sid)
    assert nudges.nudgeable_user_ids(db, b, sid, tid) == {a}
    assert nudges.nudge(db, fixed_clock, b, sid, tid, a).result is R.SENT


def test_together_everyone_but_self(db, fixed_clock):
    a, b, c = (mk(db, fixed_clock, n) for n in ("가온", "나래", "마루"))
    sid = subject(db, fixed_clock, "together", a, None, [(b, "learner"), (c, "learner")])
    tid = task(db, fixed_clock, a, sid)
    assert nudges.nudgeable_user_ids(db, a, sid, tid) == {b, c}
    assert nudges.nudge(db, fixed_clock, b, sid, tid, c).result is R.SENT
    assert nudges.nudge(db, fixed_clock, b, sid, tid, b).result is R.NOT_FOUND


def test_left_sender_or_recipient(learn):
    db, clock, sid, tid, teacher, a, b = learn
    members.leave_subject(db, clock, sid, a)
    assert nudges.nudge(db, clock, teacher, sid, tid, a).result is R.NOT_FOUND
    db.execute(
        "UPDATE subject_members SET left_at = '2026-11-02' WHERE subject_id = ? AND user_id = ?",
        (sid, teacher),
    )
    assert nudges.nudge(db, clock, teacher, sid, tid, b).result is R.NOT_FOUND


def test_archived_and_other_subject(learn):
    db, clock, sid, tid, teacher, a, b = learn
    other = subject(db, clock, "learn", teacher, "helper", [(a, "learner")])
    assert nudges.nudge(db, clock, teacher, other, tid, a).result is R.NOT_FOUND
    service.archive_subject(db, clock, sid)
    assert nudges.nudge(db, clock, teacher, sid, tid, a).result is R.NOT_FOUND


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("todo", R.SENT),
        ("redo", R.SENT),
        ("submitted", R.ALREADY_SUBMITTED),
        ("approved", R.ALREADY_SUBMITTED),
    ],
)
def test_status(learn, status, expected):
    db, clock, sid, tid, teacher, a, b = learn
    set_status(db, tid, a, status)
    assert nudges.nudge(db, clock, teacher, sid, tid, a).result is expected
    assert (a in nudges.nudgeable_user_ids(db, teacher, sid, tid)) is (expected is R.SENT)


def test_limit_across_tasks_and_senders(db, fixed_clock):
    t1, t2, a = (mk(db, fixed_clock, n) for n in ("가온", "나래", "마루"))
    sid = subject(db, fixed_clock, "learn", t1, "helper", [(t2, "helper"), (a, "learner")])
    x, y = task(db, fixed_clock, t1, sid, "하나"), task(db, fixed_clock, t1, sid, "둘")
    assert nudges.nudge(db, fixed_clock, t1, sid, x, a).result is R.SENT
    assert nudges.nudge(db, fixed_clock, t2, sid, y, a).result is R.SENT
    assert nudges.nudge(db, fixed_clock, t1, sid, x, a).result is R.LIMIT
    assert nudges.nudge(db, fixed_clock, t2, sid, y, a).result is R.LIMIT


def test_other_subject_counts_separately_and_next_day_resets(learn):
    db, clock, sid, tid, teacher, a, b = learn
    other = subject(db, clock, "learn", teacher, "helper", [(a, "learner")])
    otid = task(db, clock, teacher, other)
    for _ in range(2):
        assert nudges.nudge(db, clock, teacher, sid, tid, a).result is R.SENT
    assert nudges.nudge(db, clock, teacher, sid, tid, a).result is R.LIMIT
    assert nudges.nudge(db, clock, teacher, other, otid, a).result is R.SENT
    assert nudges.nudge(db, clock, teacher, sid, tid, b).result is R.SENT
    clock.advance(timedelta(days=1))
    assert nudges.nudge(db, clock, teacher, sid, tid, a).result is R.SENT


def test_each_recipients_timezone(db, fixed_clock):
    # 2026-11-02 15:00 UTC: already the 3rd in Seoul, still the 2nd in Los Angeles.
    t = mk(db, fixed_clock, "가온")
    seoul = mk(db, fixed_clock, "나래", "Asia/Seoul")
    la = mk(db, fixed_clock, "마루", "America/Los_Angeles")
    sid = subject(db, fixed_clock, "learn", t, "helper", [(seoul, "learner"), (la, "learner")])
    tid = task(db, fixed_clock, t, sid)
    nudges.nudge(db, fixed_clock, t, sid, tid, seoul)
    nudges.nudge(db, fixed_clock, t, sid, tid, la)
    days = {
        r["recipient_id"]: r["local_date"]
        for r in db.execute("SELECT recipient_id, local_date FROM task_nudges").rows
    }
    assert days == {seoul: "2026-11-03", la: "2026-11-02"}
    fixed_clock.advance(timedelta(hours=9))  # midnight in Los Angeles is later; Seoul is the 4th
    for _ in range(2):
        nudges.nudge(db, fixed_clock, t, sid, tid, seoul)
    assert nudges.nudge(db, fixed_clock, t, sid, tid, seoul).result is R.LIMIT
    assert nudges.nudge(db, fixed_clock, t, sid, tid, la).result is R.SENT
    assert nudges.nudge(db, fixed_clock, t, sid, tid, la).result is R.LIMIT


def test_deleting_task_keeps_count(learn):
    db, clock, sid, tid, teacher, a, b = learn
    for _ in range(2):
        nudges.nudge(db, clock, teacher, sid, tid, a)
    db.batch(
        [
            ("DELETE FROM task_assignments WHERE task_id = ?", (tid,)),
            ("DELETE FROM tasks WHERE id = ?", (tid,)),
        ]
    )
    new = task(db, clock, teacher, sid, "새 숙제")
    assert nudges.nudge(db, clock, teacher, sid, new, a).result is R.LIMIT


def test_concurrent_never_exceeds_limit(learn):
    db, clock, sid, tid, teacher, a, b = learn
    with ThreadPoolExecutor(8) as pool:
        results = list(
            pool.map(lambda _: nudges.nudge(db, clock, teacher, sid, tid, a).result, range(8))
        )
    assert results.count(R.SENT) == 2
    assert db.execute("SELECT COUNT(*) AS n FROM task_nudges").rows[0]["n"] == 2
