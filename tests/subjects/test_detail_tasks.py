from datetime import date

from app.subjects import members, service
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def assigned(db, user):
    return db.execute(
        "SELECT task_id FROM task_assignments WHERE user_id = ? ORDER BY task_id", (user,)
    ).rows


def setup(login_as, db, clock):
    c = login_as("가온")
    login_as("나래")
    sid = service.create_subject(db, clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    return c, sid


def test_list_order_and_counts(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    me = uid(db, "가온")
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    for title, due in (("멀리있는", date(2026, 12, 1)), ("가까운", date(2026, 11, 4))):
        create_task(db, fixed_clock, me, sid, title, "", due)
    db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
        " VALUES (?, ?, '지난', '2026-10-01', 'x')",
        (sid, me),
    )
    db.execute("UPDATE task_assignments SET status = 'approved' WHERE task_id = 2")
    text = c.get(f"/subjects/{sid}?more=1").text
    assert text.index("멀리있는") < text.index("끝낸 일 2") < text.index("가까운")
    assert "1명 중 0명 제출" in text and "지난" in text
    assert text.index("할 일 추가") < text.index("가까운")


def test_no_learners_opens(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 10))
    r = c.get(f"/subjects/{sid}")
    assert r.status_code == 200 and "0명 중 0명 제출" in r.text


def test_join_assigns_only_open_tasks_and_rejoin_keeps(login_as, db, fixed_clock):
    _, sid = setup(login_as, db, fixed_clock)
    me, nae = uid(db, "가온"), uid(db, "나래")
    create_task(db, fixed_clock, me, sid, "열린", "", date(2026, 11, 8))
    db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
        " VALUES (?, ?, '지난', '2026-10-01', 'x')",
        (sid, me),
    )
    members.add_member(db, fixed_clock, sid, nae, "learner")
    assert [r["task_id"] for r in assigned(db, nae)] == [1]
    members.remove_member(db, fixed_clock, sid, me, nae)
    members.add_member(db, fixed_clock, sid, nae, "learner")
    assert len(assigned(db, nae)) == 1


def test_archived_hides_create_button(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    service.archive_subject(db, fixed_clock, sid)
    r = c.get(f"/subjects/{sid}")
    assert r.status_code == 200 and f"/subjects/{sid}/tasks/new" not in r.text


def test_invite_signup_assigns_open_tasks_in_same_request(login_as, db, fixed_clock, app):
    from fastapi.testclient import TestClient

    from app.subjects import invites

    _, sid = setup(login_as, db, fixed_clock)
    me = uid(db, "가온")
    create_task(db, fixed_clock, me, sid, "열린", "", date(2026, 11, 8))
    db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
        " VALUES (?, ?, '지난', '2026-10-01', 'x')",
        (sid, me),
    )
    token, _ = invites.create_invite(db, fixed_clock, sid, "learner")
    r = TestClient(app).post(
        f"/invite/{token}", data={"name": "새내기", "password": "password1"}, follow_redirects=False
    )
    assert r.status_code == 303
    assert [a["task_id"] for a in assigned(db, uid(db, "새내기"))] == [1]


def test_rejoin_keeps_submitted_status_and_count(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    me, nae = uid(db, "가온"), uid(db, "나래")
    create_task(db, fixed_clock, me, sid, "열린", "", date(2026, 11, 8))
    members.add_member(db, fixed_clock, sid, nae, "learner")
    db.execute("UPDATE task_assignments SET status = 'submitted' WHERE user_id = ?", (nae,))
    members.remove_member(db, fixed_clock, sid, me, nae)
    members.add_member(db, fixed_clock, sid, nae, "learner")
    rows = db.execute("SELECT status FROM task_assignments WHERE user_id = ?", (nae,)).rows
    assert [r["status"] for r in rows] == ["submitted"]
    text = c.get(f"/subjects/{sid}").text
    assert "1명 기다림" in text and "나래" in text
