import pytest

from app.subjects import members, service
from app.tasks import recurrence


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    teacher = login_as("가온")
    maker = login_as("나래")
    stranger = login_as("마루")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    rid = db.execute(
        "INSERT INTO task_recurrences (subject_id, created_by, title, weekdays, start_date,"
        " created_at) VALUES (?, ?, '읽기', '0,1,2,3,4,5,6', '2026-11-01', ?) RETURNING id",
        (sid, uid(db, "나래"), fixed_clock.now().isoformat()),
    ).rows[0]["id"]
    # today is 2026-11-03 for the default time zone
    for day in ("2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"):
        tid = db.execute(
            "INSERT INTO tasks (subject_id, created_by, title, description, due_date,"
            " created_at, recurrence_id, occurrence_date) VALUES (?, ?, '읽기', '', ?, ?, ?, ?)"
            " RETURNING id",
            (sid, uid(db, "나래"), day, fixed_clock.now().isoformat(), rid, day),
        ).rows[0]["id"]
        db.execute(
            "INSERT INTO task_assignments (task_id, user_id) VALUES (?, ?)", (tid, uid(db, "나래"))
        )
        db.execute(
            "INSERT INTO recurrence_occurrences (recurrence_id, occ_date, task_id)"
            " VALUES (?, ?, ?)",
            (rid, day, tid),
        )
    # a submission on 11-05
    aid = db.execute(
        "SELECT a.id FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        " WHERE t.occurrence_date = '2026-11-05'"
    ).rows[0]["id"]
    db.execute(
        "INSERT INTO task_submissions (assignment_id, body, submitted_on, created_at)"
        " VALUES (?, 'x', '2026-11-03', ?)",
        (aid, fixed_clock.now().isoformat()),
    )
    return teacher, maker, stranger, sid, rid


def titles(db):
    return {
        r["occurrence_date"]: r["title"]
        for r in db.execute("SELECT occurrence_date, title FROM tasks").rows
    }


def edit(client, sid, rid, **kw):
    data = {"title": "쓰기", "weekdays": ["0", "1", "2", "3", "4", "5", "6"]}
    data.update(kw)
    return client.post(f"/subjects/{sid}/repeats/{rid}/edit", data=data, follow_redirects=False)


def test_edit_changes_only_future_untouched(world, db):
    _, maker, _, sid, rid = world
    r = edit(maker, sid, rid, description="설명")
    assert r.status_code == 303 and r.headers["location"].endswith("saved=recurrence_edited")
    got = titles(db)
    assert got["2026-11-04"] == "쓰기"
    assert got["2026-11-02"] == got["2026-11-03"] == got["2026-11-05"] == "읽기"
    assert db.execute("SELECT title FROM task_recurrences").rows[0]["title"] == "쓰기"


def test_edit_weekdays_deletes_and_creates(world, db):
    _, maker, _, sid, rid = world
    # 11-04 is Wednesday (2), 11-06 Friday (4); keep only Friday
    assert edit(maker, sid, rid, weekdays=["4"]).status_code == 303
    days = set(titles(db))
    assert "2026-11-04" not in days
    assert {"2026-11-02", "2026-11-03", "2026-11-05", "2026-11-06"} <= days
    assert (
        db.execute(
            "SELECT COUNT(*) AS n FROM recurrence_occurrences WHERE occ_date = '2026-11-04'"
        ).rows[0]["n"]
        == 0
    )
    # now add Thursday 11-05 (submitted, exists) and Saturday 11-07, new
    assert edit(maker, sid, rid, weekdays=["4", "5"]).status_code == 303
    assert "2026-11-07" in titles(db)
    assert (
        db.execute(
            "SELECT COUNT(*) AS n FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
            " WHERE t.occurrence_date = '2026-11-07'"
        ).rows[0]["n"]
        == 1
    )


def test_edit_end_date_deletes_later_dates(world, db):
    _, maker, _, sid, rid = world
    assert edit(maker, sid, rid, end_date="2026-11-04").status_code == 303
    days = set(titles(db))
    assert "2026-11-06" not in days and "2026-11-04" in days and "2026-11-05" in days


def test_edit_errors_under_title(world, db):
    _, maker, _, sid, rid = world
    r = edit(maker, sid, rid, title="  ")
    assert r.status_code == 400 and 'role="alert"' in r.text
    assert edit(maker, sid, rid, weekdays=[]).status_code == 400
    assert edit(maker, sid, rid, end_date="2026-10-01").status_code == 400
    assert edit(maker, sid, rid, per_amount="5").status_code == 400
    assert titles(db)["2026-11-04"] == "읽기"


def test_subject_creator_cannot_edit_but_can_stop(world, db):
    teacher, _, _, sid, rid = world
    assert teacher.get(f"/subjects/{sid}/repeats/{rid}/edit").status_code == 404
    assert edit(teacher, sid, rid).status_code == 404
    assert teacher.get(f"/subjects/{sid}/repeats/{rid}/stop").status_code == 200
    r = teacher.post(f"/subjects/{sid}/repeats/{rid}/stop", follow_redirects=False)
    assert r.status_code == 303


def test_others_and_missing_get_404(world):
    _, maker, stranger, sid, rid = world
    for path in ("edit", "stop"):
        assert stranger.get(f"/subjects/{sid}/repeats/{rid}/{path}").status_code == 404
        assert maker.get(f"/subjects/{sid}/repeats/999/{path}").status_code == 404
        assert maker.get(f"/subjects/{sid}/repeats/abc/{path}").status_code == 404
    assert stranger.post(f"/subjects/{sid}/repeats/{rid}/stop").status_code == 404
    assert edit(stranger, sid, rid).status_code == 404


def test_stop_confirm_counts_and_stop_deletes(world, db):
    _, maker, _, sid, rid = world
    page = maker.get(f"/subjects/{sid}/repeats/{rid}/stop")
    assert "2개" in page.text
    # 11-04 and 11-06 qualify; 11-05 is submitted
    assert db.execute("SELECT COUNT(*) AS n FROM tasks").rows[0]["n"] == 5
    r = maker.post(f"/subjects/{sid}/repeats/{rid}/stop", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("saved=recurrence_stopped")
    assert set(titles(db)) == {"2026-11-02", "2026-11-03", "2026-11-05"}
    assert db.execute("SELECT COUNT(*) AS n FROM task_assignments").rows[0]["n"] == 3
    assert db.execute("SELECT stopped_at FROM task_recurrences").rows[0]["stopped_at"]
    assert maker.get(f"/subjects/{sid}/repeats/{rid}/stop").status_code == 404


def test_repeat_survives_creator_leaving(world, db, fixed_clock):
    _, _, _, sid, rid = world
    members.leave_subject(db, fixed_clock, sid, uid(db, "나래"))
    members.add_member(db, fixed_clock, sid, uid(db, "마루"), "learner")
    user = db.execute("SELECT * FROM users WHERE name = '마루'").rows[0]
    db.execute("DELETE FROM recurrence_occurrences WHERE occ_date = '2026-11-04'")
    db.execute(
        "DELETE FROM task_assignments WHERE task_id IN"
        " (SELECT id FROM tasks WHERE occurrence_date = '2026-11-04')"
    )
    db.execute("DELETE FROM tasks WHERE occurrence_date = '2026-11-04'")
    recurrence.materialize(db, fixed_clock, user, [sid])
    assert "2026-11-04" in titles(db)


def test_edit_adding_weekday_does_not_backfill_past_dates(world, db, fixed_clock):
    _, maker, _, sid, rid = world
    db.execute("UPDATE task_recurrences SET weekdays = '0', start_date = '2026-10-05'")
    db.execute("DELETE FROM recurrence_occurrences")
    for monday in ("2026-10-05", "2026-10-12", "2026-10-19", "2026-10-26", "2026-11-02"):
        db.execute(
            "INSERT INTO recurrence_occurrences (recurrence_id, occ_date) VALUES (?, ?)",
            (rid, monday),
        )
    assert edit(maker, sid, rid, weekdays=["0", "2"]).status_code == 303
    before = set(titles(db))
    user = db.execute("SELECT * FROM users WHERE name = '나래'").rows[0]
    recurrence.materialize(db, fixed_clock, user, [sid])
    new = set(titles(db)) - before
    assert all(day > "2026-11-03" for day in new)
    assert "2026-10-07" not in titles(db) and "2026-11-03" not in new


def test_edit_extending_ended_repeat_is_not_allowed(world, db):
    _, maker, _, sid, rid = world
    db.execute("UPDATE task_recurrences SET end_date = '2026-11-01'")
    assert edit(maker, sid, rid, end_date="2026-12-31").status_code == 404
    assert maker.get(f"/subjects/{sid}/repeats/{rid}/edit").status_code == 404


def _comment_on(db, fixed_clock, occ_date):
    tid = db.execute("SELECT id FROM tasks WHERE occurrence_date = ?", (occ_date,)).rows[0]["id"]
    db.execute(
        "INSERT INTO task_comments (task_id, user_id, body, created_at) VALUES (?, ?, '글', ?)",
        (tid, uid(db, "나래"), fixed_clock.now().isoformat()),
    )


def test_commented_future_tasks_are_deleted_with_their_comments(world, db, fixed_clock):
    _, maker, _, sid, rid = world
    _comment_on(db, fixed_clock, "2026-11-04")
    assert edit(maker, sid, rid, weekdays=["4"]).status_code == 303
    assert "2026-11-04" not in titles(db)
    assert db.execute("SELECT COUNT(*) AS n FROM task_comments").rows[0]["n"] == 0


def test_stop_deletes_commented_future_tasks(world, db, fixed_clock):
    _, maker, _, sid, rid = world
    _comment_on(db, fixed_clock, "2026-11-04")
    r = maker.post(f"/subjects/{sid}/repeats/{rid}/stop", follow_redirects=False)
    assert r.status_code == 303
    assert "2026-11-04" not in titles(db)
    assert db.execute("SELECT COUNT(*) AS n FROM task_comments").rows[0]["n"] == 0


def test_stop_confirm_counts_comments_only_when_there_are_some(world, db, fixed_clock):
    _, maker, _, sid, rid = world
    assert "댓글" not in maker.get(f"/subjects/{sid}/repeats/{rid}/stop").text
    _comment_on(db, fixed_clock, "2026-11-04")
    _comment_on(db, fixed_clock, "2026-11-04")
    _comment_on(db, fixed_clock, "2026-11-03")  # today stays, so its comment is not counted
    assert "댓글 2개도 함께 지워져요." in maker.get(f"/subjects/{sid}/repeats/{rid}/stop").text


def _attach(db, occ_date, by):
    db.execute(
        "UPDATE tasks SET question = '선생 질문', question_by = ? WHERE occurrence_date = ?",
        (uid(db, by), occ_date),
    )


def test_edit_keeps_helpers_question_and_sets_makers_on_others(world, db):
    _, maker, _, sid, rid = world
    _attach(db, "2026-11-04", "가온")
    assert edit(maker, sid, rid, title="쓰기", question="학생 질문").status_code == 303
    rows = {
        r["occurrence_date"]: r
        for r in db.execute("SELECT * FROM tasks WHERE occurrence_date > '2026-11-03'").rows
    }
    assert rows["2026-11-04"]["title"] == "쓰기"
    assert rows["2026-11-04"]["question"] == "선생 질문"
    assert rows["2026-11-04"]["question_by"] == uid(db, "가온")
    assert rows["2026-11-06"]["question"] == "학생 질문"
    assert rows["2026-11-06"]["question_by"] == uid(db, "나래")


def _set_zone(db, name, zone):
    db.execute("UPDATE users SET timezone = ? WHERE name = ?", (zone, name))


def test_stop_uses_the_latest_today_of_the_members(world, db):
    # 23:00 on 11-02 in Shanghai is already 11-03 in Seoul, where the teacher lives
    _, maker, _, sid, rid = world
    _set_zone(db, "나래", "Asia/Shanghai")
    r = maker.post(f"/subjects/{sid}/repeats/{rid}/stop", follow_redirects=False)
    assert r.status_code == 303
    days = set(titles(db))
    assert "2026-11-03" in days  # today for the teacher
    assert "2026-11-04" not in days and "2026-11-06" not in days
    assert "2026-11-05" in days  # submitted


def test_stop_confirm_count_follows_the_latest_today(world, db):
    _, maker, _, sid, rid = world
    _set_zone(db, "나래", "Asia/Shanghai")
    text = maker.get(f"/subjects/{sid}/repeats/{rid}/stop").text
    assert "아무도 제출하지 않은 2개가" in text


def test_edit_uses_the_latest_today_of_the_members(world, db):
    _, maker, _, sid, rid = world
    _set_zone(db, "나래", "Asia/Shanghai")
    assert edit(maker, sid, rid, title="쓰기").status_code == 303
    got = titles(db)
    assert got["2026-11-03"] == "읽기" and got["2026-11-04"] == "쓰기"
