from datetime import date, timedelta

from app.subjects import service
from app.tasks import recurrence_manage


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def setup(login_as, db, clock):
    c = login_as("가온")
    sid = service.create_subject(db, clock, uid(db, "가온"), "수학", "learn", "learner")["id"]
    return c, sid, uid(db, "가온")


def add(db, sid, me, title, due, status="approved"):
    tid = db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
        " VALUES (?, ?, ?, ?, '2026-10-01T00:00:00+00:00') RETURNING id",
        (sid, me, title, due),
    ).rows[0]["id"]
    db.execute(
        "INSERT INTO task_assignments (task_id, user_id, status) VALUES (?, ?, ?)",
        (tid, me, status),
    )
    return tid


def test_later_than_six_days_is_not_in_default_list(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    # the clock's today is 2026-11-03 in the user's time zone
    add(db, sid, me, "엿새뒤", "2026-11-09", "todo")
    add(db, sid, me, "이레뒤", "2026-11-10", "todo")
    text = c.get(f"/subjects/{sid}").text
    assert "엿새뒤" in text and "이레뒤" not in text
    assert "더 보기" in text
    full = c.get(f"/subjects/{sid}?more=1").text
    assert "엿새뒤" in full and "이레뒤" in full and "더 보기" not in full


def test_fifteen_past_show_ten_then_all(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    for i in range(15):
        add(db, sid, me, f"지난{i:02d}", (date(2026, 10, 1) + timedelta(days=i)).isoformat())
    text = c.get(f"/subjects/{sid}").text
    assert sum(f"지난{i:02d}" in text for i in range(15)) == 10
    assert "끝낸 일 15개" in text and "더 보기" in text
    full = c.get(f"/subjects/{sid}?more=1").text
    assert all(f"지난{i:02d}" in full for i in range(15))


def test_ten_or_fewer_past_have_no_more_link(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    for i in range(10):
        add(db, sid, me, f"지난{i:02d}", "2026-10-01")
    assert "더 보기" not in c.get(f"/subjects/{sid}").text


def make_repeat(db, sid, creator, clock):
    db.execute(
        "INSERT INTO task_recurrences (subject_id, created_by, title, weekdays, start_date,"
        " created_at) VALUES (?, ?, '읽기', '0,2,4', '2026-12-01', ?)",
        (sid, creator, clock.now().isoformat()),
    )
    return db.execute("SELECT MAX(id) AS id FROM task_recurrences").rows[0]["id"]


def test_repeat_mark_only_on_repeated_tasks(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    rid = make_repeat(db, sid, me, fixed_clock)
    plain = add(db, sid, me, "그냥", "2026-11-05", "todo")
    rep = add(db, sid, me, "반복", "2026-11-04", "todo")
    db.execute(
        "UPDATE tasks SET recurrence_id = ?, occurrence_date = '2026-11-04' WHERE id = ?",
        (rid, rep),
    )
    text = c.get(f"/subjects/{sid}").text
    assert text.count("월·수·금") == 1
    assert text.count('class="meta-part repeat-mark"') == 1
    assert "매주" not in text
    assert "매주" not in c.get(f"/subjects/{sid}/tasks/{plain}").text
    assert "매주 월·수·금" in c.get(f"/subjects/{sid}/tasks/{rep}").text
    listing = c.get("/tasks").text
    assert "월·수·금" in listing and "매주" not in listing


def test_repeat_links_only_for_maker(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    other = login_as("나래")
    db.execute(
        "INSERT INTO subject_members (subject_id, user_id, role, joined_at)"
        " VALUES (?, ?, 'learner', '2026-10-01T00:00:00+00:00')",
        (sid, uid(db, "나래")),
    )
    rid = make_repeat(db, sid, me, fixed_clock)
    rep = add(db, sid, me, "반복", "2026-11-04", "todo")
    db.execute(
        "UPDATE tasks SET recurrence_id = ?, occurrence_date = '2026-11-04' WHERE id = ?",
        (rid, rep),
    )
    mine = c.get(f"/subjects/{sid}/tasks/{rep}").text
    assert f"/repeats/{rid}/edit" in mine and f"/repeats/{rid}/stop" in mine
    theirs = other.get(f"/subjects/{sid}/tasks/{rep}").text
    assert "매주 월·수·금" in theirs
    assert "/repeats/" not in theirs
    db.execute("UPDATE task_recurrences SET stopped_at = '2026-11-03' WHERE id = ?", (rid,))
    after = c.get(f"/subjects/{sid}/tasks/{rep}").text
    assert "/stop" not in after
    assert recurrence_manage  # imported for the rule checked above


def test_question_and_repeat_links_share_footer(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    login_as("나래")
    other = uid(db, "나래")
    db.execute(
        "INSERT INTO subject_members (subject_id, user_id, role, joined_at)"
        " VALUES (?, ?, 'learner', '2026-10-01T00:00:00+00:00')",
        (sid, other),
    )
    db.execute(
        "UPDATE subject_members SET role = 'helper' WHERE subject_id = ? AND user_id = ?",
        (sid, me),
    )
    rid = make_repeat(db, sid, me, fixed_clock)
    rep = add(db, sid, other, "반복", "2026-11-04", "todo")
    db.execute(
        "UPDATE tasks SET recurrence_id = ?, occurrence_date = '2026-11-04' WHERE id = ?",
        (rid, rep),
    )
    html = c.get(f"/subjects/{sid}/tasks/{rep}").text
    assert f"/tasks/{rep}/question" in html
    assert "card-links" not in html
    assert html.index(f"/tasks/{rep}/question") < html.index(f"/repeats/{rid}/edit")
    assert 'class="card-foot card-foot-links card-foot-next"' in html
    assert 'class="link-danger"' in html
