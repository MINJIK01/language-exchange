from tests.core.test_goals_migration import NOW, seed


def test_question_by_and_comments(db):
    uid, sid = seed(db)
    db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, created_at) VALUES (?, ?, '할 일', ?)",
        (sid, uid, NOW),
    )
    row = db.execute("SELECT id, question_by FROM tasks").rows[0]
    assert row["question_by"] is None
    db.execute(
        "INSERT INTO task_comments (task_id, user_id, body, created_at) VALUES (?, ?, '안녕', ?)",
        (row["id"], uid, NOW),
    )
    assert db.execute("SELECT body FROM task_comments").rows[0]["body"] == "안녕"
    idx = db.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='task_comments'"
    ).rows
    assert any("task" in r["name"] for r in idx)
