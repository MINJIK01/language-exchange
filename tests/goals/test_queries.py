from app.goals.progress import split_ranges
from app.goals.queries import member_progress
from app.subjects import members, service


def user(db, name):
    return db.execute(
        "INSERT INTO users (name, name_key, password_hash, created_at, password_changed_at)"
        " VALUES (?, ?, 'x', 'n', 'n') RETURNING id",
        (name, name),
    ).rows[0]["id"]


def task(db, sid, gid, uid, status, start, end):
    tid = db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, created_at, goal_id,"
        " range_start, range_end)"
        " VALUES (?, ?, 't', 'n', ?, ?, ?) RETURNING id",
        (sid, uid, gid, start, end),
    ).rows[0]["id"]
    db.execute(
        "INSERT INTO task_assignments (task_id, user_id, status) VALUES (?, ?, ?)",
        (tid, uid, status),
    )


def setup(db, clock):
    owner = user(db, "가온")
    s = service.create_subject(db, clock, owner, "수학", "learn", "helper")
    sid = s["id"]
    gid = db.execute(
        "INSERT INTO subject_goals (subject_id, text, total, unit, created_by, created_at)"
        " VALUES (?, 'g', 100, '쪽', ?, 'n') RETURNING id",
        (sid, owner),
    ).rows[0]["id"]
    return owner, sid, gid


def add_learner(db, clock, sid, name):
    u = user(db, name)
    members.add_member(db, clock, sid, u, "learner")
    return u


def test_split_ranges():
    c, p = split_ranges(
        [
            ("approved", 1, 10),
            ("submitted", 5, 8),
            ("redo", 1, 3),
            ("todo", 1, 2),
            ("approved", None, None),
        ]
    )
    assert c == [(1, 10)] and p == [(5, 8)]


def test_done_and_pending(db, fixed_clock):
    _, sid, gid = setup(db, fixed_clock)
    a = add_learner(db, fixed_clock, sid, "나래")
    task(db, sid, gid, a, "approved", 1, 10)
    task(db, sid, gid, a, "approved", 5, 20)
    task(db, sid, gid, a, "submitted", 18, 25)
    task(db, sid, gid, a, "redo", 30, 40)
    p = member_progress(db, sid)[a]
    assert (p.done, p.pending, p.total) == (20, 5, 100)


def test_left_excluded_and_late_joiner(db, fixed_clock):
    _, sid, gid = setup(db, fixed_clock)
    a = add_learner(db, fixed_clock, sid, "나래")
    b = add_learner(db, fixed_clock, sid, "다솜")
    task(db, sid, gid, b, "approved", 1, 5)
    db.execute("UPDATE subject_members SET left_at = 'n' WHERE user_id = ?", (a,))
    res = member_progress(db, sid)
    assert a not in res
    assert res[b].done == 5


def test_past_goal_ignored(db, fixed_clock):
    owner, sid, gid = setup(db, fixed_clock)
    a = add_learner(db, fixed_clock, sid, "나래")
    task(db, sid, gid, a, "approved", 1, 10)
    db.execute("UPDATE subject_goals SET ended_at = 'n' WHERE id = ?", (gid,))
    db.execute(
        "INSERT INTO subject_goals (subject_id, text, total, unit, created_by, created_at)"
        " VALUES (?, 'g2', 50, '쪽', ?, 'n')",
        (sid, owner),
    )
    assert member_progress(db, sid)[a].done == 0
