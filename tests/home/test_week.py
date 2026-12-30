from datetime import timedelta

from app.auth import service as auth
from app.home.week import week_counts

NOW = "2026-11-02T15:00:00+00:00"


def make_user(db, clock, name, tz="Asia/Seoul"):
    auth.create_user(db, clock, name, "password1", timezone=tz)
    return int(db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"])


def make_subject(db, members, archived=False):
    sid = int(
        db.execute(
            "INSERT INTO subjects (created_by, name, kind, archived_at, created_at)"
            " VALUES (?, 'x', 'together', ?, ?) RETURNING id",
            (members[0], NOW if archived else None, NOW),
        ).rows[0]["id"]
    )
    for uid in members:
        db.execute(
            "INSERT INTO subject_members (subject_id, user_id, role, joined_at)"
            " VALUES (?, ?, 'learner', ?)",
            (sid, uid, NOW),
        )
    return sid


def add_task(db, sid, due, statuses):
    tid = int(
        db.execute(
            "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
            " VALUES (?, (SELECT created_by FROM subjects WHERE id = ?), 't', ?, ?) RETURNING id",
            (sid, sid, due, NOW),
        ).rows[0]["id"]
    )
    for uid, status in statuses.items():
        db.execute(
            "INSERT INTO task_assignments (task_id, user_id, status) VALUES (?, ?, ?)",
            (tid, uid, status),
        )


def view(db, clock, uid):
    return [(c.name, c.is_me, c.done, c.total) for c in week_counts(db, clock, uid)]


def test_me_first_others_by_name_and_redo_not_counted(db, fixed_clock):
    me = make_user(db, fixed_clock, "하늘")
    b = make_user(db, fixed_clock, "나래")
    a = make_user(db, fixed_clock, "가온")
    s = make_subject(db, [me, b, a])
    add_task(db, s, "2026-11-04", {me: "approved", b: "submitted", a: "redo"})
    add_task(db, s, "2026-11-08", {me: "todo", b: "todo", a: "todo"})
    add_task(db, s, "2026-11-09", {me: "approved"})
    add_task(db, s, "2026-11-01", {me: "approved"})
    assert view(db, fixed_clock, me) == [
        ("하늘", True, 1, 2),
        ("가온", False, 0, 2),
        ("나래", False, 1, 2),
    ]


def test_other_subjects_and_archived_hidden(db, fixed_clock):
    me = make_user(db, fixed_clock, "하늘")
    friend = make_user(db, fixed_clock, "가온")
    stranger = make_user(db, fixed_clock, "다솜")
    shared = make_subject(db, [me, friend])
    add_task(db, shared, "2026-11-04", {me: "todo", friend: "approved"})
    other = make_subject(db, [friend, stranger])
    add_task(db, other, "2026-11-04", {friend: "approved", stranger: "approved"})
    old = make_subject(db, [me, friend], archived=True)
    add_task(db, old, "2026-11-04", {me: "approved", friend: "approved"})
    assert view(db, fixed_clock, me) == [("하늘", True, 0, 1), ("가온", False, 1, 1)]


def test_each_timezone_has_own_week(db, fixed_clock):
    # 2026-11-02 15:00 UTC: Tue 00:00 in Seoul, Mon 07:00 in Los Angeles.
    me = make_user(db, fixed_clock, "하늘", "Asia/Seoul")
    la = make_user(db, fixed_clock, "가온", "America/Los_Angeles")
    s = make_subject(db, [me, la])
    add_task(db, s, "2026-11-04", {me: "approved", la: "approved"})
    add_task(db, s, "2026-11-10", {me: "todo", la: "todo"})
    assert view(db, fixed_clock, me) == [("하늘", True, 1, 1), ("가온", False, 1, 1)]
    fixed_clock.advance(timedelta(days=6))
    # Seoul is now Mon 11-09 (next week), Los Angeles is still Sun 11-08.
    assert view(db, fixed_clock, me) == [("하늘", True, 0, 1), ("가온", False, 1, 1)]


def test_monday_and_sunday_due_dates_count(db, fixed_clock):
    me = make_user(db, fixed_clock, "하늘")
    s = make_subject(db, [me])
    add_task(db, s, "2026-11-01", {me: "approved"})
    add_task(db, s, "2026-11-02", {me: "approved"})
    add_task(db, s, "2026-11-08", {me: "todo"})
    add_task(db, s, "2026-11-09", {me: "approved"})
    assert view(db, fixed_clock, me) == [("하늘", True, 1, 2)]


def test_tasks_far_outside_window_ignored(db, fixed_clock):
    me = make_user(db, fixed_clock, "하늘")
    s = make_subject(db, [me])
    add_task(db, s, "2026-10-01", {me: "approved"})
    add_task(db, s, "2027-01-01", {me: "approved"})
    assert view(db, fixed_clock, me) == []


def test_people_who_left_hidden_until_they_rejoin(db, fixed_clock):
    me = make_user(db, fixed_clock, "하늘")
    friend = make_user(db, fixed_clock, "가온")
    s = make_subject(db, [me, friend])
    add_task(db, s, "2026-11-04", {me: "approved", friend: "approved"})
    db.execute(
        "UPDATE subject_members SET left_at = ? WHERE subject_id = ? AND user_id = ?",
        (NOW, s, friend),
    )
    assert view(db, fixed_clock, me) == [("하늘", True, 1, 1)]
    db.execute(
        "UPDATE subject_members SET left_at = NULL WHERE subject_id = ? AND user_id = ?",
        (s, friend),
    )
    assert view(db, fixed_clock, me) == [("하늘", True, 1, 1), ("가온", False, 1, 1)]


def test_viewer_who_left_is_not_listed(db, fixed_clock):
    me = make_user(db, fixed_clock, "하늘")
    friend = make_user(db, fixed_clock, "가온")
    s = make_subject(db, [me, friend])
    add_task(db, s, "2026-11-04", {me: "approved", friend: "todo"})
    db.execute(
        "UPDATE subject_members SET left_at = ? WHERE subject_id = ? AND user_id = ?",
        (NOW, s, me),
    )
    assert [c.name for c in week_counts(db, fixed_clock, me)] == []


def test_section_hidden_when_nothing_due(login_as, db, fixed_clock):
    html = login_as().get("/").text
    assert "이번 주" not in html


def test_section_rendered_with_text_and_no_leak(login_as, db, fixed_clock):
    client = login_as("하늘")
    me = int(db.execute("SELECT id FROM users WHERE name = '하늘'").rows[0]["id"])
    friend = make_user(db, fixed_clock, "가온")
    stranger = make_user(db, fixed_clock, "다솜")
    s = make_subject(db, [me, friend])
    add_task(db, s, "2026-11-04", {me: "approved", friend: "todo"})
    add_task(db, s, "2026-11-05", {me: "todo", friend: "todo"})
    other = make_subject(db, [friend, stranger])
    add_task(db, other, "2026-11-04", {friend: "approved", stranger: "approved"})
    html = client.get("/").text
    assert "이번 주" in html and "2개 중 1개" in html and "2개 중 0개" in html
    assert "다솜" not in html


def test_title_has_no_number_and_empty_notice_comes_first(login_as, db, fixed_clock):
    client = login_as("하늘")
    me = int(db.execute("SELECT id FROM users WHERE name = '하늘'").rows[0]["id"])
    s = make_subject(db, [me])
    add_task(db, s, "2026-11-04", {me: "approved"})
    html = client.get("/").text
    assert 'class="count"' not in html.split("이번 주")[1].split("</h2>")[0]
    assert html.index("오늘 할 일이 없어요") < html.index("이번 주")
