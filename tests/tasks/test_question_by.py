from datetime import date

import pytest

from app.subjects import members, service
from app.tasks import manage, submissions
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    teacher = login_as("가온")
    learner = login_as("나래")
    outsider = login_as("다솜")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    tid = create_task(db, fixed_clock, uid(db, "나래"), sid, "숙제", "설명", date(2026, 11, 10))[
        "id"
    ]
    return teacher, learner, outsider, sid, tid


def _task(db, tid):
    return db.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).rows[0]


def _save(client, sid, tid, question):
    return client.post(
        f"/subjects/{sid}/tasks/{tid}/question", data={"question": question}, follow_redirects=False
    )


def test_helper_attaches_question_and_nothing_else_changes(world, db):
    teacher, _, _, sid, tid = world
    before = _task(db, tid)
    assert _save(teacher, sid, tid, "무엇을 배웠나요?").status_code == 303
    after = _task(db, tid)
    assert after["question"] == "무엇을 배웠나요?"
    assert after["question_by"] == uid(db, "가온")
    for key in ("title", "description", "due_date", "range_start", "range_end"):
        assert after[key] == before[key]


def test_blank_clears_question_and_author(world, db):
    teacher, _, _, sid, tid = world
    _save(teacher, sid, tid, "질문")
    _save(teacher, sid, tid, "  ")
    task = _task(db, tid)
    assert task["question"] is None and task["question_by"] is None


def test_invalid_question_400(world, db):
    teacher, _, _, sid, tid = world
    assert _save(teacher, sid, tid, "가" * 201).status_code == 400
    assert _task(db, tid)["question"] is None


def test_link_shown_to_helper_only(world):
    teacher, learner, _, sid, tid = world
    url = f"/subjects/{sid}/tasks/{tid}"
    assert f"{url}/question" in teacher.get(url).text
    assert f"{url}/question" not in learner.get(url).text


@pytest.mark.parametrize("who", [1, 2])
def test_learner_and_outsider_get_404(world, db, who):
    client = world[who]
    _, _, _, sid, tid = world
    assert client.get(f"/subjects/{sid}/tasks/{tid}/question").status_code == 404
    assert _save(client, sid, tid, "끼어듦").status_code == 404
    assert _task(db, tid)["question"] is None


def test_helper_cannot_touch_own_task(world, db, fixed_clock):
    teacher, _, _, sid, _ = world
    own = create_task(db, fixed_clock, uid(db, "가온"), sid, "내 것", "", date(2026, 11, 10))["id"]
    assert teacher.get(f"/subjects/{sid}/tasks/{own}/question").status_code == 404


def test_together_subject_404(login_as, db, fixed_clock):
    a = login_as("가온")
    login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "함께", "together", None)["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    tid = create_task(db, fixed_clock, uid(db, "나래"), sid, "숙제", "", date(2026, 11, 10))["id"]
    assert a.get(f"/subjects/{sid}/tasks/{tid}/question").status_code == 404
    assert _save(a, sid, tid, "질문").status_code == 404


def test_after_submission_no_link_and_not_saved(world, db, fixed_clock):
    teacher, _, _, sid, tid = world
    submissions.submit(db, fixed_clock, uid(db, "나래"), sid, tid, "했어요", "")
    url = f"/subjects/{sid}/tasks/{tid}"
    assert f"{url}/question" not in teacher.get(url).text
    assert _save(teacher, sid, tid, "늦음").status_code == 409
    assert _task(db, tid)["question"] is None


def test_racing_submission_gives_409(world, db, fixed_clock, monkeypatch):
    teacher, _, _, sid, tid = world
    monkeypatch.setattr(manage, "has_submissions", lambda *a: False)
    submissions.submit(db, fixed_clock, uid(db, "나래"), sid, tid, "했어요", "")
    response = _save(teacher, sid, tid, "끼어듦")
    assert response.status_code == 409
    assert "tasks.error.question_locked" not in response.text
    assert _task(db, tid)["question"] is None


def test_archived_subject_blocked(world, db, fixed_clock):
    teacher, _, _, sid, tid = world
    db.execute("UPDATE subjects SET archived_at = ? WHERE id = ?", ("2026-11-01", sid))
    assert _save(teacher, sid, tid, "질문").status_code == 409
    assert _task(db, tid)["question"] is None


def test_creator_cannot_override_helpers_question(world, db):
    teacher, learner, _, sid, tid = world
    _save(teacher, sid, tid, "선생 질문")
    edit = f"/subjects/{sid}/tasks/{tid}/edit"
    page = learner.get(edit).text
    assert 'name="question"' not in page
    assert "가온의 질문: 선생 질문" in page
    data = {"title": "새 제목", "description": "", "due_date": "2026-11-12"}
    learner.post(edit, data={**data, "question": "내 질문", "question_field": "1"})
    learner.post(edit, data={**data, "question": "", "question_field": "1"})
    task = _task(db, tid)
    assert task["question"] == "선생 질문"
    assert task["question_by"] == uid(db, "가온")
    assert task["title"] == "새 제목"


def test_creator_question_is_theirs_and_helper_takes_over(world, db):
    teacher, learner, _, sid, tid = world
    data = {"title": "숙제", "description": "", "due_date": "2026-11-10"}
    learner.post(
        f"/subjects/{sid}/tasks/{tid}/edit",
        data={**data, "question": "내 질문", "question_field": "1"},
    )
    assert _task(db, tid)["question_by"] == uid(db, "나래")
    _save(teacher, sid, tid, "바뀐 질문")
    assert _task(db, tid)["question_by"] == uid(db, "가온")


def test_create_with_question_records_creator(world, db, fixed_clock):
    _, _, _, sid, _ = world
    tid = create_task(
        db, fixed_clock, uid(db, "나래"), sid, "새", "", date(2026, 11, 10), question="무엇?"
    )["id"]
    assert _task(db, tid)["question_by"] == uid(db, "나래")


def test_submit_screen_asker_name(world, db, fixed_clock):
    teacher, learner, _, sid, tid = world
    url = f"/subjects/{sid}/tasks/{tid}"
    db.execute("UPDATE tasks SET question = '질문' WHERE id = ?", (tid,))
    assert "나래의 질문" in learner.get(url).text
    _save(teacher, sid, tid, "선생 질문")
    assert "가온의 질문" in learner.get(url).text
