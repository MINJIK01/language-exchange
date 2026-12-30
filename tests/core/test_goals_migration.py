import pytest

from app.core.db import DatabaseError

NOW = "2026-11-02T15:00:00+00:00"


def seed(db):
    uid = db.execute(
        "INSERT INTO users (name, name_key, password_hash, created_at, password_changed_at) "
        "VALUES ('가온', '가온', 'x', ?, ?) RETURNING id",
        (NOW, NOW),
    ).rows[0]["id"]
    sid = db.execute(
        "INSERT INTO subjects (created_by, name, kind, created_at) "
        "VALUES (?, '영어', 'x', ?) RETURNING id",
        (uid, NOW),
    ).rows[0]["id"]
    return uid, sid


def add_goal(db, uid, sid):
    return db.execute(
        "INSERT INTO subject_goals (subject_id, text, created_by, created_at) "
        "VALUES (?, '목표', ?, ?) RETURNING id",
        (sid, uid, NOW),
    ).rows[0]["id"]


def test_goal_tables_and_task_columns(db):
    uid, sid = seed(db)
    gid = add_goal(db, uid, sid)
    db.execute(
        "INSERT INTO tasks "
        "(subject_id, created_by, title, created_at, goal_id, range_start, range_end) "
        "VALUES (?, ?, '할 일', ?, ?, 1, 5)",
        (sid, uid, NOW, gid),
    )
    row = db.execute("SELECT goal_id, range_start, range_end FROM tasks").rows[0]
    assert (row["goal_id"], row["range_start"], row["range_end"]) == (gid, 1, 5)
    aid = db.execute(
        "INSERT INTO goal_achievements (goal_id, user_id, status) "
        "VALUES (?, ?, 'todo') RETURNING id",
        (gid, uid),
    ).rows[0]["id"]
    with pytest.raises(DatabaseError):
        db.execute("INSERT INTO goal_achievements (goal_id, user_id) VALUES (?, ?)", (gid, uid))
    subm = db.execute(
        "INSERT INTO goal_achievement_submissions (achievement_id, submitted_on, created_at) "
        "VALUES (?, '2026-11-03', ?) RETURNING id",
        (aid, NOW),
    ).rows[0]["id"]
    db.execute(
        "INSERT INTO goal_achievement_reviews (submission_id, reviewer_id, result, created_at) "
        "VALUES (?, ?, 'ok', ?)",
        (subm, uid, NOW),
    )
    assert db.execute("SELECT COUNT(*) AS n FROM goal_achievement_reviews").rows[0]["n"] == 1


def test_one_current_goal_per_subject(db):
    uid, sid = seed(db)
    gid = add_goal(db, uid, sid)
    with pytest.raises(DatabaseError):
        add_goal(db, uid, sid)
    db.execute("UPDATE subject_goals SET ended_at = ? WHERE id = ?", (NOW, gid))
    add_goal(db, uid, sid)
