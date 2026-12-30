import threading
from datetime import UTC, datetime, timedelta

import pytest

from app.auth import service as auth
from app.core.clock import FixedClock
from app.subjects import members, service
from app.tasks import recurrence
from app.tasks.manage import delete_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def user(db, name):
    return auth.get_user(db, uid(db, name))


@pytest.fixture
def world(db, fixed_clock):
    auth.create_user(db, fixed_clock, "가온", "password1")
    auth.create_user(db, fixed_clock, "나래", "password1")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    return sid


def repeat(db, clock, sid, weekdays="0,2,4", start="2026-11-03", end=None, per=None, goal=None):
    return db.execute(
        "INSERT INTO task_recurrences (subject_id, created_by, title, weekdays, start_date,"
        " end_date, per_amount, goal_id, created_at) VALUES (?, ?, '읽기', ?, ?, ?, ?, ?, ?)"
        " RETURNING id",
        (sid, uid(db, "가온"), weekdays, start, end, per, goal, clock.now().isoformat()),
    ).rows[0]["id"]


def goal(db, clock, sid, total=100):
    return db.execute(
        "INSERT INTO subject_goals (subject_id, text, target_date, total, unit, created_by,"
        " created_at) VALUES (?, '책', '2026-12-31', ?, '쪽', ?, ?) RETURNING id",
        (sid, total, uid(db, "가온"), clock.now().isoformat()),
    ).rows[0]["id"]


def run(db, clock, sid, name="가온"):
    recurrence.materialize(db, clock, user(db, name), [sid])


def dues(db):
    return [r["due_date"] for r in db.execute("SELECT due_date FROM tasks ORDER BY due_date").rows]


def test_window_makes_each_date_once(db, fixed_clock, world):
    repeat(db, fixed_clock, world)
    run(db, fixed_clock, world)
    run(db, fixed_clock, world)
    assert dues(db) == ["2026-11-04", "2026-11-06", "2026-11-09"]
    assert db.execute("SELECT COUNT(*) AS n FROM task_assignments").rows[0]["n"] == 3


def test_end_date_inclusive(db, fixed_clock, world):
    repeat(db, fixed_clock, world, end="2026-11-06")
    run(db, fixed_clock, world)
    assert dues(db) == ["2026-11-04", "2026-11-06"]


def test_reaches_back_thirty_days(db, fixed_clock, world):
    repeat(db, fixed_clock, world, weekdays="0,1,2,3,4,5,6", start="2026-09-01")
    run(db, fixed_clock, world)
    days = dues(db)
    assert days[0] == "2026-10-04" and days[-1] == "2026-11-09" and len(days) == 37


def test_year_boundary(db, fixed_clock, world):
    clock = FixedClock(datetime(2026, 12, 29, 15, 0, tzinfo=UTC))  # Seoul Dec 30, Wednesday
    repeat(db, clock, world, start="2026-12-30")
    run(db, clock, world)
    assert dues(db) == ["2026-12-30", "2027-01-01", "2027-01-04"]


def test_time_zones_use_own_today_without_duplicates(db, fixed_clock, world):
    auth.create_user(db, fixed_clock, "다온", "password1", timezone="America/Los_Angeles")
    repeat(db, fixed_clock, world, weekdays="0,1,2,3,4,5,6", start="2026-11-01")
    run(db, fixed_clock, world, "가온")  # Seoul Nov 3
    run(db, fixed_clock, world, "다온")  # Los Angeles Nov 2
    days = dues(db)
    assert days == sorted(set(days)) and days[0] == "2026-11-01" and days[-1] == "2026-11-09"
    assert len(days) == 9


def test_two_threads_make_one_task(db, fixed_clock, world):
    repeat(db, fixed_clock, world)
    threads = [threading.Thread(target=run, args=(db, fixed_clock, world)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert dues(db) == ["2026-11-04", "2026-11-06", "2026-11-09"]
    assert db.execute("SELECT COUNT(*) AS n FROM task_assignments").rows[0]["n"] == 3
    assert db.execute("SELECT COUNT(*) AS n FROM recurrence_occurrences").rows[0]["n"] == 3


def test_archived_and_stopped_make_nothing(db, fixed_clock, world):
    rid = repeat(db, fixed_clock, world)
    service.archive_subject(db, fixed_clock, world)
    run(db, fixed_clock, world)
    assert dues(db) == []
    db.execute("UPDATE subjects SET archived_at = NULL WHERE id = ?", (world,))
    db.execute("UPDATE task_recurrences SET stopped_at = '2026-11-03' WHERE id = ?", (rid,))
    run(db, fixed_clock, world)
    assert dues(db) == []


def test_unarchive_skips_days_while_archived(db, fixed_clock, world):
    repeat(db, fixed_clock, world, weekdays="0,1,2,3,4,5,6", start="2026-10-30")
    service.archive_subject(db, fixed_clock, world)
    later = FixedClock(fixed_clock.now() + timedelta(days=3))  # Seoul Nov 6
    service.unarchive_subject(db, later, world)
    run(db, later, world)
    assert dues(db)[0] == "2026-11-06"


def test_deleted_date_does_not_return(db, fixed_clock, world):
    repeat(db, fixed_clock, world)
    run(db, fixed_clock, world)
    task = db.execute("SELECT id FROM tasks ORDER BY due_date").rows[0]["id"]
    delete_task(db, uid(db, "가온"), world, task)
    run(db, fixed_clock, world)
    assert dues(db) == ["2026-11-06", "2026-11-09"]
    row = db.execute("SELECT * FROM recurrence_occurrences WHERE occ_date = '2026-11-04'").rows[0]
    assert row["task_id"] is None


def test_delete_from_screen_then_open(login_as, db, fixed_clock):
    client = login_as("다온")
    sid = service.create_subject(db, fixed_clock, uid(db, "다온"), "영어", "learn", "helper")["id"]
    db.execute(
        "INSERT INTO task_recurrences (subject_id, created_by, title, weekdays, start_date,"
        " created_at) VALUES (?, ?, '읽기', '0,1,2,3,4,5,6', '2026-11-03', ?)",
        (sid, uid(db, "다온"), fixed_clock.now().isoformat()),
    )
    assert client.get(f"/subjects/{sid}").status_code == 200
    task = db.execute("SELECT id FROM tasks ORDER BY id").rows[0]["id"]
    r = client.post(f"/subjects/{sid}/tasks/{task}/delete", follow_redirects=False)
    assert r.status_code == 303
    assert client.get(f"/subjects/{sid}").status_code == 200
    assert client.get("/").status_code == 200
    assert db.execute("SELECT COUNT(*) AS n FROM tasks WHERE id = ?", (task,)).rows[0]["n"] == 0


def test_late_task_is_assigned_to_people_then_present(db, fixed_clock, world):
    auth.create_user(db, fixed_clock, "다온", "password1")
    later = FixedClock(fixed_clock.now() + timedelta(days=2))
    members.add_member(db, later, world, uid(db, "다온"), "learner")
    repeat(db, fixed_clock, world, weekdays="0,1,2,3,4,5,6", start="2026-11-03")
    run(db, later, world)
    rows = db.execute(
        "SELECT t.due_date AS d, a.user_id AS u FROM task_assignments a"
        " JOIN tasks t ON t.id = a.task_id"
    ).rows
    late = {r["u"] for r in rows if r["d"] == "2026-11-04"}
    assert late == {uid(db, "나래")}
    assert uid(db, "다온") in {r["u"] for r in rows if r["d"] == "2026-11-06"}


def test_failed_assignment_leaves_nothing_then_recovers(app, db, fixed_clock, world):
    repeat(db, fixed_clock, world, weekdays="0")
    real = db.batch
    state = {"fail": True}

    def flaky(statements):
        if state["fail"] and any("task_assignments" in s for s, _ in statements):
            statements = [
                (s.replace("INSERT INTO task_assignments", "INSERT INTO no_such_table"), p)
                for s, p in statements
            ]
        return real(statements)

    db.batch = flaky
    try:
        run(db, fixed_clock, world)  # does not raise
        assert dues(db) == []
        assert db.execute("SELECT COUNT(*) AS n FROM recurrence_occurrences").rows[0]["n"] == 0
        state["fail"] = False
        run(db, fixed_clock, world)
    finally:
        del db.batch
    assert dues(db) == ["2026-11-09"]
    assert db.execute("SELECT COUNT(*) AS n FROM recurrence_occurrences").rows[0]["n"] == 1


def test_amounts_split_with_remainder_and_finish(db, fixed_clock, world):
    gid = goal(db, fixed_clock, world, total=10)
    rid = repeat(db, fixed_clock, world, per=4, goal=gid)
    run(db, fixed_clock, world)
    ranges = [
        (r["range_start"], r["range_end"])
        for r in db.execute("SELECT * FROM tasks ORDER BY due_date").rows
    ]
    assert ranges == [(1, 4), (5, 8), (9, 10)]
    assert db.execute("SELECT stopped_at FROM task_recurrences WHERE id = ?", (rid,)).rows[0][
        "stopped_at"
    ]


def test_amount_continues_after_manual_range_and_new_goal_total(db, fixed_clock, world):
    gid = goal(db, fixed_clock, world, total=100)
    repeat(db, fixed_clock, world, per=10, goal=gid, weekdays="2")
    db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at, goal_id,"
        " range_start, range_end) VALUES (?, ?, '직접', '2026-11-03', ?, ?, 1, 25)",
        (world, uid(db, "가온"), fixed_clock.now().isoformat(), gid),
    )
    run(db, fixed_clock, world)
    assert db.execute(
        "SELECT range_start, range_end FROM tasks WHERE recurrence_id IS NOT NULL"
    ).rows == [{"range_start": 26, "range_end": 35}]
    db.execute("UPDATE subject_goals SET total = 40 WHERE id = ?", (gid,))
    later = FixedClock(fixed_clock.now() + timedelta(days=7))
    run(db, later, world)
    last = db.execute(
        "SELECT range_start, range_end FROM tasks WHERE recurrence_id IS NOT NULL ORDER BY id"
    ).rows
    assert last[0] == {"range_start": 26, "range_end": 35}
    assert last[1] == {"range_start": 36, "range_end": 40}
