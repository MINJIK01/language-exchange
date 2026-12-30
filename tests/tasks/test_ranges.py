from datetime import date

import pytest

from app.goals import service as goals
from app.subjects import members, service
from app.tasks import submissions
from app.tasks.ranges import InvalidRange, next_start
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    owner = login_as("가온")
    learner = login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "책", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    set_goal(db, fixed_clock, sid, "300")
    return owner, learner, sid


def set_goal(db, clock, sid, total, mode="edit"):
    g = goals.validate_goal("책 끝내기", "", total, "쪽")
    if mode == "edit" and goals.current_goal(db, sid) is None:
        mode = "new"
    if mode == "new":
        goals.replace_goal(db, clock, uid(db, "가온"), sid, g)


def make(db, clock, sid, start, end, who="나래"):
    return create_task(db, clock, uid(db, who), sid, "숙제", "", date(2026, 11, 10), start, end)


def goal_id(db, sid):
    return goals.current_goal(db, sid)["id"]


def test_first_task_starts_at_one_and_next_follows(world, db, fixed_clock):
    _, _, sid = world
    assert next_start(db, goal_id(db, sid)) == 1
    first = make(db, fixed_clock, sid, None, 148)
    assert (first["range_start"], first["range_end"], first["goal_id"]) == (
        1,
        148,
        goal_id(db, sid),
    )
    assert make(db, fixed_clock, sid, None, 160)["range_start"] == 149


def test_deleting_latest_returns_start(world, db, fixed_clock, client):
    owner, learner, sid = world
    make(db, fixed_clock, sid, None, 148)
    second = make(db, fixed_clock, sid, None, 160)
    assert learner.post(f"/subjects/{sid}/tasks/{second['id']}/delete").status_code in (200, 303)
    assert next_start(db, goal_id(db, sid)) == 149


def test_earlier_range_created_later(world, db, fixed_clock):
    _, _, sid = world
    make(db, fixed_clock, sid, 101, 148)
    make(db, fixed_clock, sid, 1, 10)
    assert next_start(db, goal_id(db, sid)) == 149


def test_new_goal_starts_at_one(world, db, fixed_clock):
    _, _, sid = world
    make(db, fixed_clock, sid, None, 148)
    set_goal(db, fixed_clock, sid, "50", "new")
    assert make(db, fixed_clock, sid, None, 5)["range_start"] == 1


@pytest.mark.parametrize(("start", "end"), [(10, 5), (None, 301), (0, 5), (301, 301), (5, None)])
def test_invalid_range_rejected(world, db, fixed_clock, start, end):
    _, _, sid = world
    with pytest.raises(InvalidRange):
        make(db, fixed_clock, sid, start, end)
    assert db.execute("SELECT COUNT(*) AS n FROM tasks").rows[0]["n"] == 0


def test_no_end_means_no_range(world, db, fixed_clock):
    _, _, sid = world
    assert make(db, fixed_clock, sid, None, None)["range_end"] is None


def test_range_fixed_when_other_tasks_change(world, db, fixed_clock):
    _, learner, sid = world
    a = make(db, fixed_clock, sid, None, 148)
    b = make(db, fixed_clock, sid, None, 160)
    data = {"title": "x", "description": "", "due_date": "2026-11-12"}
    assert (
        learner.post(f"/subjects/{sid}/tasks/{a['id']}/edit", data=data, follow_redirects=False)
    ).status_code == 303
    learner.post(f"/subjects/{sid}/tasks/{a['id']}/delete")
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (b["id"],)).rows[0]
    assert (row["range_start"], row["range_end"]) == (149, 160)


def edit(client, sid, tid, **kw):
    data = {"title": "x", "description": "", "due_date": "2026-11-12", "range_fields": "1", **kw}
    return client.post(f"/subjects/{sid}/tasks/{tid}/edit", data=data, follow_redirects=False)


def test_edit_range_and_validation(world, db, fixed_clock):
    owner, learner, sid = world
    t = make(db, fixed_clock, sid, None, 148)
    assert edit(learner, sid, t["id"], range_start="5", range_end="20").status_code == 303
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (t["id"],)).rows[0]
    assert (row["range_start"], row["range_end"]) == (5, 20)
    assert edit(learner, sid, t["id"], range_start="5", range_end="301").status_code == 400
    assert edit(learner, sid, t["id"], range_start="9", range_end="8").status_code == 400
    assert edit(owner, sid, t["id"], range_start="1", range_end="2").status_code == 404
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (t["id"],)).rows[0]
    assert (row["range_start"], row["range_end"]) == (5, 20)


def test_edit_range_rejected_after_submission(world, db, fixed_clock):
    _, learner, sid = world
    t = make(db, fixed_clock, sid, None, 148)
    other = uid(db, "나래")
    submissions.submit(db, fixed_clock, other, sid, t["id"], "했어요", "")
    assert edit(learner, sid, t["id"], range_start="1", range_end="10").status_code == 400
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (t["id"],)).rows[0]
    assert (row["range_start"], row["range_end"]) == (1, 148)


def test_screens_show_range(world, db, fixed_clock):
    _, learner, sid = world
    make(db, fixed_clock, sid, None, 124)
    t = make(db, fixed_clock, sid, None, 148)
    page = learner.get(f"/subjects/{sid}/tasks/{t['id']}").text
    assert "125~148쪽" in page
    assert "125~148쪽" in learner.get("/tasks").text
    assert "149쪽부터" in learner.get(f"/subjects/{sid}/tasks/new").text


def test_edit_screen_hint_has_start_number(world, db, fixed_clock):
    _, learner, sid = world
    make(db, fixed_clock, sid, None, 124)
    t = make(db, fixed_clock, sid, None, 148)
    page = learner.get(f"/subjects/{sid}/tasks/{t['id']}/edit").text
    assert "125쪽부터" in page


def test_edit_adds_range_with_only_end_fills_start(world, db, fixed_clock):
    _, learner, sid = world
    make(db, fixed_clock, sid, None, 10)
    t = make(db, fixed_clock, sid, None, None)
    assert edit(learner, sid, t["id"], range_end="20").status_code == 303
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (t["id"],)).rows[0]
    assert (row["range_start"], row["range_end"]) == (11, 20)


def test_edit_blank_range_clears_it(world, db, fixed_clock):
    _, learner, sid = world
    t = make(db, fixed_clock, sid, None, 10)
    assert edit(learner, sid, t["id"], range_start="", range_end="").status_code == 303
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (t["id"],)).rows[0]
    assert (row["range_start"], row["range_end"]) == (None, None)


def test_edit_only_end_keeps_own_start(world, db, fixed_clock):
    _, learner, sid = world
    t = make(db, fixed_clock, sid, None, 10)
    assert edit(learner, sid, t["id"], range_start="", range_end="20").status_code == 303
    row = db.execute("SELECT * FROM tasks WHERE id = ?", (t["id"],)).rows[0]
    assert (row["range_start"], row["range_end"]) == (1, 20)
