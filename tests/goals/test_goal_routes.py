import pytest

from app.goals import service as goals
from app.subjects import members, service


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def setup(login_as, db, clock):
    owner = login_as("가온")
    other = login_as("나래")
    outsider = login_as("다솜")
    s = service.create_subject(db, clock, uid(db, "가온"), "수학", "learn", "helper")
    members.add_member(db, clock, s["id"], uid(db, "나래"), "learner")
    return owner, other, outsider, s["id"]


def form(**kw):
    data = {"mode": "edit", "goal_text": "책 끝내기", "goal_total": "300", "goal_unit": "쪽"}
    return {**data, **kw}


def rows(db):
    return db.execute("SELECT * FROM subject_goals ORDER BY id").rows


def test_creator_sets_current_goal(login_as, db, fixed_clock):
    owner, _, _, sid = setup(login_as, db, fixed_clock)
    assert owner.get(f"/subjects/{sid}/goal").status_code == 200
    r = owner.post(f"/subjects/{sid}/goal", data=form(goal_date="2026-12-31"))
    assert r.status_code == 200
    (row,) = rows(db)
    assert (row["text"], row["total"], row["unit"], row["target_date"]) == (
        "책 끝내기",
        300,
        "쪽",
        "2026-12-31",
    )
    assert row["ended_at"] is None and "책 끝내기" in r.text


def test_new_goal_keeps_old_as_past(login_as, db, fixed_clock):
    owner, _, _, sid = setup(login_as, db, fixed_clock)
    owner.post(f"/subjects/{sid}/goal", data=form())
    r = owner.post(f"/subjects/{sid}/goal", data=form(mode="new", goal_text="다른 책"))
    old, new = rows(db)
    assert old["ended_at"] is not None and new["ended_at"] is None
    assert "책 끝내기" in r.text and "다른 책" in r.text


def test_past_goal_end_date_is_local(login_as, db, fixed_clock):
    owner, _, _, sid = setup(login_as, db, fixed_clock)
    owner.post(f"/subjects/{sid}/goal", data=form())
    r = owner.post(f"/subjects/{sid}/goal", data=form(mode="new", goal_text="다른 책"))
    assert "2026-11-03" in r.text and "2026-11-02" not in r.text


def test_edit_changes_same_row(login_as, db, fixed_clock):
    owner, _, _, sid = setup(login_as, db, fixed_clock)
    owner.post(f"/subjects/{sid}/goal", data=form())
    owner.post(f"/subjects/{sid}/goal", data=form(goal_text="고친 목표"))
    (row,) = rows(db)
    assert row["text"] == "고친 목표" and row["ended_at"] is None


def test_others_get_404(login_as, db, fixed_clock):
    owner, other, outsider, sid = setup(login_as, db, fixed_clock)
    for c in (other, outsider):
        assert c.get(f"/subjects/{sid}/goal").status_code == 404
        assert c.post(f"/subjects/{sid}/goal", data=form()).status_code == 404
    assert owner.get("/subjects/999/goal").status_code == 404
    assert rows(db) == []


@pytest.mark.parametrize(
    "bad",
    [
        {"goal_total": "300", "goal_unit": ""},
        {"goal_text": "가" * 81},
        {"goal_total": "100001"},
        {"goal_total": "0"},
        {"goal_unit": "열한글자열한글자열한글"},
        {"goal_date": "2026-13-01"},
        {"goal_text": ""},
        {"goal_total": "", "goal_unit": "쪽"},
    ],
)
def test_invalid_goal_rejected(login_as, db, fixed_clock, bad):
    owner, _, _, sid = setup(login_as, db, fixed_clock)
    assert owner.post(f"/subjects/{sid}/goal", data=form(**bad)).status_code == 400
    assert rows(db) == []


def test_limits_accepted():
    g = goals.validate_goal("가" * 80, "", "100000", "가" * 10)
    assert g.total == 100000


def _ranged_task(db, sid, goal_id, end):
    db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, created_at, goal_id, range_start,"
        " range_end) VALUES (?, 1, 't', '2026-11-02', ?, 1, ?)",
        (sid, goal_id, end),
    )


def test_ranged_tasks_lock_unit_and_total(login_as, db, fixed_clock):
    owner, _, _, sid = setup(login_as, db, fixed_clock)
    owner.post(f"/subjects/{sid}/goal", data=form())
    _ranged_task(db, sid, rows(db)[0]["id"], 50)
    assert owner.post(f"/subjects/{sid}/goal", data=form(goal_unit="강")).status_code == 400
    assert owner.post(f"/subjects/{sid}/goal", data=form(goal_total="49")).status_code == 400
    assert owner.post(f"/subjects/{sid}/goal", data=form(goal_total="")).status_code == 400
    assert owner.post(f"/subjects/{sid}/goal", data=form(goal_total="50")).status_code == 200
    assert (
        owner.post(f"/subjects/{sid}/goal", data=form(mode="new", goal_unit="강")).status_code
        == 200
    )


def test_goal_on_subject_creation(login_as, db, fixed_clock):
    owner = login_as("가온")
    data = {
        "name": "영어",
        "kind": "learn",
        "role": "learner",
        "goal_text": "회화",
        "goal_total": "10",
        "goal_unit": "강",
    }
    assert owner.post("/subjects/new", data=data).status_code == 200
    (row,) = rows(db)
    sub = db.execute("SELECT id FROM subjects").rows[0]
    assert row["subject_id"] == sub["id"] and row["text"] == "회화"
    bad = owner.post("/subjects/new", data={**data, "name": "수학", "goal_unit": ""})
    assert bad.status_code == 400
    assert len(db.execute("SELECT id FROM subjects").rows) == 1
    plain = owner.post("/subjects/new", data={"name": "과학", "kind": "learn", "role": "learner"})
    assert plain.status_code == 200 and len(rows(db)) == 1
