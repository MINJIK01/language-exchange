from datetime import date

from app.subjects import members, service
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def world(login_as, db, clock):
    teacher = login_as("가온")
    student = login_as("나래")
    sid = service.create_subject(db, clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, clock, sid, uid(db, "나래"), "learner")
    return teacher, student, sid


def repeat_tasks(db, clock, sid, dues):
    me = uid(db, "가온")
    rid = db.execute(
        "INSERT INTO task_recurrences (subject_id, created_by, title, weekdays, start_date,"
        " stopped_at, created_at) VALUES (?, ?, '매일 풀기', '0,1,2,3,4,5,6', '2026-11-01',"
        " '2026-11-01', 'n') RETURNING id",
        (sid, me),
    ).rows[0]["id"]
    ids = []
    for i, due in enumerate(dues):
        tid = create_task(db, clock, me, sid, f"풀이{i}", "", due)["id"]
        db.execute("UPDATE tasks SET recurrence_id = ? WHERE id = ?", (rid, tid))
        ids.append(tid)
    return ids


def test_repeat_shows_nearest_only_then_next(login_as, db, fixed_clock):
    teacher, student, sid = world(login_as, db, fixed_clock)
    ids = repeat_tasks(
        db, fixed_clock, sid, [date(2026, 11, 5), date(2026, 11, 6), date(2026, 11, 13)]
    )
    text = student.get(f"/subjects/{sid}").text
    assert "풀이0" in text and "풀이1" not in text and "풀이2" not in text
    assert "할 일 1</a>" in text
    db.execute("UPDATE task_assignments SET status = 'submitted' WHERE task_id = ?", (ids[0],))
    text = student.get(f"/subjects/{sid}").text
    assert "풀이0" in text and "풀이1" in text and "풀이2" not in text


def test_due_today_repeats_all_show(login_as, db, fixed_clock):
    _, student, sid = world(login_as, db, fixed_clock)
    ids = repeat_tasks(
        db, fixed_clock, sid, [date(2026, 11, 3), date(2026, 11, 3), date(2026, 11, 6)]
    )
    db.execute("UPDATE tasks SET due_date = '2026-11-02' WHERE id = ?", (ids[1],))
    text = student.get(f"/subjects/{sid}").text
    assert "풀이0" in text and "풀이1" in text and "풀이2" in text


def test_learner_second_line_has_no_counts(login_as, db, fixed_clock):
    teacher, student, sid = world(login_as, db, fixed_clock)
    create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 5))
    db.execute(
        "INSERT INTO task_comments (task_id, user_id, body, created_at) VALUES (1, ?, '안녕', 'n')",
        (uid(db, "가온"),),
    )
    assert "명 중" not in student.get(f"/subjects/{sid}").text
    assert "댓글 1" not in student.get(f"/subjects/{sid}").text
    assert "1명 중 0명 제출" in teacher.get(f"/subjects/{sid}").text
    assert "댓글 1" in teacher.get(f"/subjects/{sid}").text
