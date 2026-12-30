from datetime import date, timedelta

import pytest

from app.auth.service import InvalidName, create_user
from app.subjects.service import create_subject
from app.tasks.service import (
    VISIBLE_ASSIGNMENT,
    InvalidDescription,
    InvalidDueDate,
    create_task,
    ensure_assignments,
)

TODAY = date(2026, 11, 3)  # 15:00 UTC is already the 3rd in Asia/Seoul


def _user(db, clock, name, **kw):
    return int(create_user(db, clock, name, "password1", **kw)["id"])


def _join(db, subject_id, user_id, role="learner"):
    db.execute(
        "INSERT INTO subject_members (subject_id, user_id, role, joined_at) VALUES (?, ?, ?, 'x')",
        (subject_id, user_id, role),
    )


@pytest.fixture
def setup(db, fixed_clock):
    owner = _user(db, fixed_clock, "가온")
    subject = int(create_subject(db, fixed_clock, owner, "영어", "learn", "helper")["id"])
    return owner, subject


def _count(db, table):
    return db.execute(f"SELECT COUNT(*) AS n FROM {table}").rows[0]["n"]


def _mk(db, clock, owner, subject, **kw):
    args = {"title": "단어", "description": "", "due_date": TODAY}
    args.update(kw)
    return create_task(db, clock, owner, subject, **args)


def test_tables_and_null_due_date(db, setup):
    owner, subject = setup
    db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, created_at) VALUES (?, ?, 't', 'x')",
        (subject, owner),
    )
    names = {r["name"] for r in db.execute("SELECT name FROM sqlite_master").rows}
    assert {"tasks", "task_assignments", "task_submissions", "task_reviews"} <= names


def test_create_assigns_all_learners(db, fixed_clock, setup):
    owner, subject = setup
    _join(db, subject, _user(db, fixed_clock, "나래"))
    _join(db, subject, _user(db, fixed_clock, "다온"))
    _join(db, subject, _user(db, fixed_clock, "라온"), "helper")
    _mk(db, fixed_clock, owner, subject)
    assert _count(db, "tasks") == 1
    assert _count(db, "task_assignments") == 2


def test_no_learners(db, fixed_clock, setup):
    owner, subject = setup
    _mk(db, fixed_clock, owner, subject)
    assert _count(db, "tasks") == 1
    assert _count(db, "task_assignments") == 0


def test_batch_failure_creates_nothing(db, fixed_clock, setup, monkeypatch):
    owner, subject = setup
    _join(db, subject, _user(db, fixed_clock, "나래"))
    db.execute(
        "CREATE TRIGGER boom BEFORE INSERT ON task_assignments BEGIN SELECT RAISE(ABORT, 'x'); END"
    )
    with pytest.raises(Exception):  # noqa: B017
        _mk(db, fixed_clock, owner, subject)
    assert _count(db, "tasks") == 0


@pytest.mark.parametrize(
    ("kw", "exc"),
    [
        ({"title": ""}, InvalidName),
        ({"title": "a" * 81}, InvalidName),
        ({"description": "a" * 2001}, InvalidDescription),
        ({"due_date": TODAY - timedelta(days=1)}, InvalidDueDate),
        ({"due_date": date(2027, 11, 4)}, InvalidDueDate),
        ({"due_date": None}, InvalidDueDate),
    ],
)
def test_invalid_input(db, fixed_clock, setup, kw, exc):
    owner, subject = setup
    with pytest.raises(exc):
        _mk(db, fixed_clock, owner, subject, **kw)
    assert _count(db, "tasks") == 0


def test_valid_limits(db, fixed_clock, setup):
    owner, subject = setup
    _mk(db, fixed_clock, owner, subject, title="a" * 80, description="b" * 2000)
    _mk(db, fixed_clock, owner, subject, due_date=date(2027, 11, 3))


def test_ensure_assignments_idempotent_and_deadline(db, fixed_clock, setup):
    owner, subject = setup
    _mk(db, fixed_clock, owner, subject, due_date=TODAY)
    late = _user(db, fixed_clock, "나래")
    _join(db, subject, late)
    for _ in range(3):
        ensure_assignments(db, fixed_clock, late)
        ensure_assignments(db, fixed_clock, late, subject)
    assert _count(db, "task_assignments") == 1
    # A task whose due date has passed for the person is not assigned.
    db.execute("UPDATE tasks SET due_date = '2026-11-02'")
    db.execute("DELETE FROM task_assignments")
    ensure_assignments(db, fixed_clock, late)
    assert _count(db, "task_assignments") == 0


def test_ensure_uses_user_timezone(db, fixed_clock, setup):
    owner, subject = setup
    _mk(db, fixed_clock, owner, subject, due_date=TODAY)
    la = _user(db, fixed_clock, "나래", timezone="America/Los_Angeles")
    _join(db, subject, la)
    db.execute("UPDATE tasks SET due_date = '2026-11-02'")
    ensure_assignments(db, fixed_clock, la)  # still Nov 2 in Los Angeles
    assert _count(db, "task_assignments") == 1


def test_ensure_skips_helpers(db, fixed_clock, setup):
    owner, subject = setup
    _mk(db, fixed_clock, owner, subject)
    ensure_assignments(db, fixed_clock, owner)
    assert _count(db, "task_assignments") == 0


def test_left_member_hidden_and_resumes(db, fixed_clock, setup):
    owner, subject = setup
    me = _user(db, fixed_clock, "나래")
    _join(db, subject, me)
    _mk(db, fixed_clock, owner, subject)
    _mk(db, fixed_clock, owner, subject, title="문법")
    db.execute("UPDATE task_assignments SET status = 'approved' WHERE id = 1")
    q = (
        "SELECT a.id FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        f" WHERE a.user_id = ? AND {VISIBLE_ASSIGNMENT}"
    )
    assert len(db.execute(q, (me,)).rows) == 2
    db.execute("UPDATE subject_members SET left_at = 'x' WHERE user_id = ?", (me,))
    assert [r["id"] for r in db.execute(q, (me,)).rows] == [1]
    db.execute("UPDATE subject_members SET left_at = NULL WHERE user_id = ?", (me,))
    ensure_assignments(db, fixed_clock, me)
    assert len(db.execute(q, (me,)).rows) == 2
    assert _count(db, "task_assignments") == 2


def test_review_requires_reviewer(db, fixed_clock, setup):
    owner, subject = setup
    _join(db, subject, _user(db, fixed_clock, "나래"))
    _mk(db, fixed_clock, owner, subject)
    db.execute(
        "INSERT INTO task_submissions (assignment_id, submitted_on, created_at)"
        " VALUES (1, '2026-11-03', 'x')"
    )
    with pytest.raises(Exception):  # noqa: B017
        db.execute(
            "INSERT INTO task_reviews (submission_id, result, created_at)"
            " VALUES (1, 'approved', 'x')"
        )
    db.execute(
        "INSERT INTO task_reviews (submission_id, reviewer_id, result, created_at)"
        " VALUES (1, ?, 'approved', 'x')",
        (owner,),
    )


def test_role_change_hides_unconfirmed(db, fixed_clock, setup):
    owner, subject = setup
    me = _user(db, fixed_clock, "나래")
    _join(db, subject, me)
    _mk(db, fixed_clock, owner, subject)
    _mk(db, fixed_clock, owner, subject, title="문법")
    db.execute("UPDATE task_assignments SET status = 'approved' WHERE id = 1")
    db.execute("UPDATE subject_members SET role = 'helper' WHERE user_id = ?", (me,))
    q = (
        "SELECT a.id FROM task_assignments a JOIN tasks t ON t.id = a.task_id"
        f" WHERE a.user_id = ? AND {VISIBLE_ASSIGNMENT}"
    )
    assert [r["id"] for r in db.execute(q, (me,)).rows] == [1]


def test_description_newlines_and_control_chars(db, fixed_clock, setup):
    owner, subject = setup
    task = _mk(db, fixed_clock, owner, subject, description="가\r\n나\n다")
    assert task["description"] == "가\n나\n다"
    with pytest.raises(InvalidDescription):
        _mk(db, fixed_clock, owner, subject, description="a\x00b")


def test_description_tabs_become_spaces(db, fixed_clock, setup):
    owner, subject = setup
    task = _mk(db, fixed_clock, owner, subject, description="가\t나")
    assert task["description"] == "가 나"


def test_create_assigns_each_learner_once_across_subjects(db, fixed_clock, setup):
    owner, subject = setup
    other = int(create_subject(db, fixed_clock, owner, "수학", "learn", "helper")["id"])
    _mk(db, fixed_clock, owner, other, title="먼저")
    learners = [_user(db, fixed_clock, n) for n in ("나래", "다온", "라온")]
    for u in learners:
        _join(db, subject, u)
    for i in range(4):
        _mk(db, fixed_clock, owner, subject, title=f"할일{i}")
    rows = db.execute(
        "SELECT t.id AS tid, a.user_id AS uid FROM task_assignments a"
        " JOIN tasks t ON t.id = a.task_id WHERE t.subject_id = ?",
        (subject,),
    ).rows
    assert len(rows) == 12
    for tid in {r["tid"] for r in rows}:
        assert sorted(r["uid"] for r in rows if r["tid"] == tid) == sorted(learners)
