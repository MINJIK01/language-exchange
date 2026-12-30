import pytest

from app.subjects import members, service
from app.tasks import recurrence


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    owner = login_as("가온")
    login_as("나래")
    stranger = login_as("마루")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    return owner, stranger, sid


def _post(client, sid, **kw):
    data = {"title": "읽기", "repeat": "1", "weekdays": ["0", "2"], "start_date": "2026-11-04"}
    data.update(kw)
    return client.post(f"/subjects/{sid}/tasks/new", data=data, follow_redirects=False)


def _count(db):
    return db.execute("SELECT COUNT(*) AS n FROM task_recurrences").rows[0]["n"]


def _goal(db, clock, sid, total=100, target="2026-11-10"):
    db.execute(
        "INSERT INTO subject_goals (subject_id, text, target_date, total, unit, created_by,"
        " created_at) VALUES (?, '책', ?, ?, '쪽', ?, ?)",
        (sid, target, total, uid(db, "가온"), clock.now().isoformat()),
    )


def test_creates_repeat_without_amount(world, db):
    owner, _, sid = world
    r = _post(owner, sid)
    assert r.status_code == 303
    row = db.execute("SELECT * FROM task_recurrences").rows[0]
    assert row["weekdays"] == "0,2" and row["per_amount"] is None and row["end_date"] is None
    assert db.execute("SELECT COUNT(*) AS n FROM tasks").rows[0]["n"] == 0


def test_no_weekday_is_rejected(world, db):
    owner, _, sid = world
    r = _post(owner, sid, weekdays=[])
    assert r.status_code == 400 and 'role="alert"' in r.text
    assert _count(db) == 0


def test_date_rules(world, db):
    owner, _, sid = world
    assert _post(owner, sid, start_date="2026-11-02").status_code == 400
    assert _post(owner, sid, start_date="").status_code == 400
    assert _post(owner, sid, end_date="2026-11-03").status_code == 400
    assert _post(owner, sid, end_date="zzz").status_code == 400
    assert _count(db) == 0
    assert _post(owner, sid, end_date="2026-12-01").status_code == 303


def test_twenty_first_is_rejected_and_stopped_do_not_count(world, db):
    owner, _, sid = world
    for _ in range(20):
        assert _post(owner, sid).status_code == 303
    assert _post(owner, sid).status_code == 400
    assert _count(db) == 20
    db.execute("UPDATE task_recurrences SET stopped_at = '2026-11-03' WHERE id = 1")
    assert _post(owner, sid).status_code == 303
    assert _post(owner, sid).status_code == 400


def test_ended_do_not_count(world, db):
    owner, _, sid = world
    for _ in range(20):
        _post(owner, sid)
    db.execute("UPDATE task_recurrences SET end_date = '2026-11-02' WHERE id = 1")
    assert _post(owner, sid).status_code == 303


def test_amount_prefilled_and_blank_saves_null(world, db, fixed_clock):
    owner, _, sid = world
    _goal(db, fixed_clock, sid)
    page = owner.get(f"/subjects/{sid}/tasks/new").text
    # 100 pages over 2026-11-04..2026-11-10 (7 days) is 15 each
    assert 'name="per_amount" value="15"' in page
    assert page.count('name="weekdays"') == 7 and page.count('name="weekdays" value') == 7
    assert page.count("checked") >= 7  # every day starts chosen, matching the amount
    assert _post(owner, sid, per_amount="").status_code == 303
    assert _post(owner, sid, per_amount="12").status_code == 303
    rows = db.execute("SELECT per_amount, goal_id FROM task_recurrences ORDER BY id").rows
    assert rows[0]["per_amount"] is None and rows[0]["goal_id"] is not None
    assert rows[1]["per_amount"] == 12


def test_invalid_amount(world, db, fixed_clock):
    owner, _, sid = world
    assert _post(owner, sid, per_amount="3").status_code == 400  # no goal total
    _goal(db, fixed_clock, sid)
    for bad in ("0", "101", "x"):
        assert _post(owner, sid, per_amount=bad).status_code == 400
    assert _count(db) == 0


def test_no_amount_field_without_goal_total(world, db, fixed_clock):
    owner, _, sid = world
    _goal(db, fixed_clock, sid, total=None)
    assert 'name="per_amount"' not in owner.get(f"/subjects/{sid}/tasks/new").text


def test_no_prefill_without_target_date(world, db, fixed_clock):
    owner, _, sid = world
    _goal(db, fixed_clock, sid, target=None)
    assert 'name="per_amount" value=""' in owner.get(f"/subjects/{sid}/tasks/new").text


def test_non_member_and_other_subject_get_404(world, db, fixed_clock):
    _, stranger, sid = world
    assert _post(stranger, sid).status_code == 404
    assert stranger.get(f"/subjects/{sid}/tasks/new").status_code == 404
    assert _post(stranger, 999).status_code == 404
    assert _count(db) == 0


def test_error_keeps_values(world):
    owner, _, sid = world
    r = _post(owner, sid, title="제목 유지", weekdays=["1"], start_date="2020-01-01")
    assert 'value="제목 유지"' in r.text and "checked" in r.text


def test_normal_task_still_works(world, db):
    owner, _, sid = world
    r = owner.post(
        f"/subjects/{sid}/tasks/new",
        data={"title": "숙제", "due_date": "2026-11-10"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and "/tasks/" in r.headers["location"]
    assert _count(db) == 0


def test_parse_weekdays():
    assert recurrence.parse_weekdays(["0", "6", "6", "9", "x", "9" * 5000, "1" * 5000]) == {0, 6}
    with pytest.raises(recurrence.NoWeekdays):
        recurrence.parse_weekdays(["7"])
