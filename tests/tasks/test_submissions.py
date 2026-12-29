from datetime import date

import pytest

from app.subjects import members, service
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    owner = login_as("가온")
    learner = login_as("나래")
    login_as("마루")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    tid = create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 10))["id"]
    return owner, learner, sid, tid


def _submit(client, sid, tid, body="내 글", link=""):
    return client.post(
        f"/subjects/{sid}/tasks/{tid}/submit",
        data={"body": body, "link": link},
        follow_redirects=False,
    )


def _state(db):
    return db.execute(
        "SELECT a.status, a.first_submitted_on, (SELECT COUNT(*) FROM task_submissions) AS n"
        " FROM task_assignments a WHERE a.user_id = ?",
        (uid(db, "나래"),),
    ).rows[0]


def test_submit_then_resubmit_keeps_history(world, db):
    _, learner, sid, tid = world
    assert _submit(learner, sid, tid, "첫 글").status_code == 303
    s = _state(db)
    assert (s["status"], s["n"]) == ("submitted", 1)
    assert _submit(learner, sid, tid, "둘째 글").status_code == 303
    assert _state(db)["n"] == 2
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "첫 글" in page and "둘째 글" in page


def test_redo_can_resubmit(world, db):
    _, learner, sid, tid = world
    _submit(learner, sid, tid)
    db.execute("UPDATE task_assignments SET status = 'redo'")
    assert _submit(learner, sid, tid, "다시").status_code == 303
    assert _state(db)["status"] == "submitted"


def test_approved_is_rejected_and_nothing_changes(world, db):
    _, learner, sid, tid = world
    _submit(learner, sid, tid)
    db.execute("UPDATE task_assignments SET status = 'approved'")
    assert _submit(learner, sid, tid, "또").status_code == 409
    s = _state(db)
    assert (s["status"], s["n"]) == ("approved", 1)


def test_unassigned_participant_gets_404(world, db):
    owner, _, sid, tid = world
    assert _submit(owner, sid, tid).status_code == 404
    assert _state(db)["n"] == 0


def test_bad_task_id_404(world):
    _, learner, sid, _ = world
    assert _submit(learner, sid, "abc").status_code == 404
    assert _submit(learner, sid, 999).status_code == 404


@pytest.mark.parametrize(
    "body,link",
    [
        ("가" * 5001, ""),
        ("", ""),
        ("a\x00b", ""),
        ("글", "ftp://example.com/x"),
        ("글", "javascript:alert(1)"),
        ("글", "https://a.com https://b.com"),
    ],
)
def test_invalid_input_keeps_form(world, db, body, link):
    _, learner, sid, tid = world
    r = _submit(learner, sid, tid, body, link)
    assert r.status_code == 400
    assert 'role="alert"' in r.text
    assert body.replace("\x00", "") in r.text or not body
    assert _state(db)["n"] == 0


def test_valid_limits_and_link_attributes(world, db):
    _, learner, sid, tid = world
    assert _submit(learner, sid, tid, "가" * 5000, "https://example.com/a").status_code == 303
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert 'href="https://example.com/a" target="_blank" rel="noopener noreferrer"' in page


def test_late_days_and_first_date_fixed(world, db, fixed_clock):
    from datetime import timedelta

    _, learner, sid, tid = world
    fixed_clock.advance(timedelta(days=10))  # 2026-11-13, three days after due
    _submit(learner, sid, tid)
    first = _state(db)["first_submitted_on"]
    assert "3일 늦게 제출" in learner.get(f"/subjects/{sid}/tasks/{tid}").text
    fixed_clock.advance(timedelta(days=1))
    _submit(learner, sid, tid, "또")
    assert _state(db)["first_submitted_on"] == first


def test_script_in_body_is_escaped(world):
    _, learner, sid, tid = world
    _submit(learner, sid, tid, "<script>alert(1)</script>")
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "<script>alert" not in page and "&lt;script&gt;" in page


def test_archived_subject_409(world, db, fixed_clock):
    _, learner, sid, tid = world
    service.archive_subject(db, fixed_clock, sid)
    assert _submit(learner, sid, tid).status_code == 409
