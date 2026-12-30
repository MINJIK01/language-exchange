import pytest

from app.goals import achievements as ach
from app.goals import service as goals
from app.subjects import members, service


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def setup(login_as, db, clock, total=None):
    a = login_as("가온")
    b = login_as("나래")
    c = login_as("다솜")
    out = login_as("라온")
    s = service.create_subject(db, clock, uid(db, "가온"), "수학", "learn", "learner")
    sid = s["id"]
    members.add_member(db, clock, sid, uid(db, "나래"), "learner")
    members.add_member(db, clock, sid, uid(db, "다솜"), "helper")
    goals.replace_goal(
        db,
        clock,
        uid(db, "가온"),
        sid,
        goals.GoalInput("책 끝내기", None, total, "쪽" if total else None),
    )
    gid = goals.current_goal(db, sid)["id"]
    return a, b, c, out, sid, gid


def url(sid, gid, tail="achievement"):
    return f"/subjects/{sid}/goals/{gid}/{tail}"


def status(db, name):
    rows = db.execute(
        "SELECT status FROM goal_achievements WHERE user_id = ?", (uid(db, name),)
    ).rows
    return rows[0]["status"] if rows else None


def test_submit_without_total_waits_for_review(login_as, db, fixed_clock):
    a, _, _, _, sid, gid = setup(login_as, db, fixed_clock)
    r = a.post(url(sid, gid), data={"body": "다 했어요", "link": ""})
    assert r.status_code == 200
    assert status(db, "가온") == "submitted"
    assert a.get(url(sid, gid)).status_code == 200


@pytest.mark.parametrize("body", ["", "  ", "가" * 5001])
def test_invalid_body(login_as, db, fixed_clock, body):
    a, _, _, _, sid, gid = setup(login_as, db, fixed_clock, 100)
    assert a.post(url(sid, gid), data={"body": body}).status_code == 400
    assert status(db, "가온") is None


def test_max_body_ok(login_as, db, fixed_clock):
    a, _, _, _, sid, gid = setup(login_as, db, fixed_clock)
    assert a.post(url(sid, gid), data={"body": "가" * 5000}).status_code == 200


def test_approve_and_self_denied(login_as, db, fixed_clock):
    a, b, c, _, sid, gid = setup(login_as, db, fixed_clock)
    a.post(url(sid, gid), data={"body": "했어요"})
    sub = db.execute("SELECT id FROM goal_achievement_submissions").rows[0]["id"]
    assert a.post(url(sid, gid, f"achievements/{sub}/approve")).status_code == 404
    assert status(db, "가온") == "submitted"
    assert b.post(url(sid, gid, f"achievements/{sub}/approve")).status_code == 200
    assert status(db, "가온") == "approved"
    assert a.post(url(sid, gid), data={"body": "또"}).status_code == 409


def test_redo_then_resubmit(login_as, db, fixed_clock):
    a, b, _, _, sid, gid = setup(login_as, db, fixed_clock)
    a.post(url(sid, gid), data={"body": "했어요"})
    sub = db.execute("SELECT id FROM goal_achievement_submissions").rows[0]["id"]
    bad = b.post(url(sid, gid, f"achievements/{sub}/redo"), data={"comment": " "})
    assert bad.status_code == 400
    ok = b.post(url(sid, gid, f"achievements/{sub}/redo"), data={"comment": "더"})
    assert ok.status_code == 200 and status(db, "가온") == "redo"
    a.post(url(sid, gid), data={"body": "다시"})
    assert status(db, "가온") == "submitted"
    assert len(db.execute("SELECT id FROM goal_achievement_submissions").rows) == 2
    stale = b.post(url(sid, gid, f"achievements/{sub}/approve"))
    assert stale.status_code == 409


def test_helper_can_review_but_not_submit(login_as, db, fixed_clock):
    a, _, c, _, sid, gid = setup(login_as, db, fixed_clock)
    assert c.post(url(sid, gid), data={"body": "x"}).status_code == 404
    a.post(url(sid, gid), data={"body": "했어요"})
    sub = db.execute("SELECT id FROM goal_achievement_submissions").rows[0]["id"]
    assert c.post(url(sid, gid, f"achievements/{sub}/approve")).status_code == 200
    assert status(db, "가온") == "approved"


def test_outsider_and_missing_are_404(login_as, db, fixed_clock):
    a, _, _, out, sid, gid = setup(login_as, db, fixed_clock)
    assert out.get(url(sid, gid)).status_code == 404
    assert out.post(url(sid, gid), data={"body": "x"}).status_code == 404
    assert out.post(url(sid, gid, "achievements/1/approve")).status_code == 404
    assert a.post(url(sid, gid + 99), data={"body": "x"}).status_code == 404
    assert a.get(url(sid, "abc")).status_code == 404
    assert a.post(url(sid, gid, "achievements/99/approve")).status_code == 404


def test_summary_counts(login_as, db, fixed_clock):
    a, b, _, _, sid, gid = setup(login_as, db, fixed_clock)
    members.add_member(db, fixed_clock, sid, uid(db, "라온"), "learner")
    assert ach.summary(db, sid) == ach.Summary(0, 3)
    a.post(url(sid, gid), data={"body": "했어요"})
    sub = db.execute("SELECT id FROM goal_achievement_submissions").rows[0]["id"]
    assert ach.summary(db, sid).achieved == 0
    b.post(url(sid, gid, f"achievements/{sub}/approve"))
    assert ach.summary(db, sid) == ach.Summary(1, 3)
    assert ach.summary(db, 9999) == ach.Summary(0, 0)


def _switch_goal(db, clock, sid):
    goals.replace_goal(
        db, clock, uid(db, "가온"), sid, goals.GoalInput("새 목표", None, None, None)
    )
    return goals.current_goal(db, sid)["id"]


def test_ended_goal_can_still_be_approved(login_as, db, fixed_clock):
    a, b, _, _, sid, gid = setup(login_as, db, fixed_clock)
    a.post(url(sid, gid), data={"body": "다 했어요"})
    new_gid = _switch_goal(db, fixed_clock, sid)
    assert ach.summary(db, sid, new_gid) == ach.Summary(0, 2)
    page = b.get(url(sid, gid)).text
    assert "달성 확인" in page and "다시 해 줘" not in page
    sub = db.execute("SELECT id FROM goal_achievement_submissions").rows[0]["id"]
    assert b.post(url(sid, gid, f"achievements/{sub}/approve")).status_code == 200
    assert status(db, "가온") == "approved"
    assert ach.summary(db, sid, new_gid) == ach.Summary(0, 2)


def test_ended_goal_redo_is_409(login_as, db, fixed_clock):
    a, b, _, _, sid, gid = setup(login_as, db, fixed_clock)
    a.post(url(sid, gid), data={"body": "다 했어요"})
    _switch_goal(db, fixed_clock, sid)
    sub = db.execute("SELECT id FROM goal_achievement_submissions").rows[0]["id"]
    r = b.post(url(sid, gid, f"achievements/{sub}/redo"), data={"comment": "더"})
    assert r.status_code == 409 and status(db, "가온") == "submitted"


def test_ended_goal_new_submission_is_409(login_as, db, fixed_clock):
    a, _, _, _, sid, gid = setup(login_as, db, fixed_clock)
    _switch_goal(db, fixed_clock, sid)
    assert a.post(url(sid, gid), data={"body": "늦었어요"}).status_code == 409
    assert status(db, "가온") is None


def test_today_lists_pending_achievements(login_as, db, fixed_clock):
    a, b, c, out, sid, gid = setup(login_as, db, fixed_clock)
    assert "책 끝내기" not in b.get("/").text
    a.post(url(sid, gid), data={"body": "다 했어요"})
    page = b.get("/").text
    assert "책 끝내기" in page and url(sid, gid) in page
    assert "책 끝내기" not in a.get("/").text
    assert "책 끝내기" not in out.get("/").text
    _switch_goal(db, fixed_clock, sid)
    assert url(sid, gid) in b.get("/").text
    sub = db.execute("SELECT id FROM goal_achievement_submissions").rows[0]["id"]
    b.post(url(sid, gid, f"achievements/{sub}/approve"))
    assert "책 끝내기" not in b.get("/").text


def test_today_skips_left_and_archived(login_as, db, fixed_clock):
    a, b, _, _, sid, gid = setup(login_as, db, fixed_clock)
    a.post(url(sid, gid), data={"body": "다 했어요"})
    db.execute(
        "UPDATE subject_members SET left_at = '2026-01-01' WHERE user_id = ?", (uid(db, "가온"),)
    )
    assert "책 끝내기" not in b.get("/").text
    db.execute("UPDATE subject_members SET left_at = NULL WHERE user_id = ?", (uid(db, "가온"),))
    assert "책 끝내기" in b.get("/").text
    db.execute("UPDATE subjects SET archived_at = '2026-01-01' WHERE id = ?", (sid,))
    assert "책 끝내기" not in b.get("/").text
