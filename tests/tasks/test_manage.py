from datetime import date

import pytest

from app.subjects import members, service
from app.tasks import submissions
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    owner = login_as("가온")
    learner = login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    tid = create_task(db, fixed_clock, uid(db, "나래"), sid, "숙제", "설명", date(2026, 11, 10))[
        "id"
    ]
    return owner, learner, sid, tid


def _edit(client, sid, tid, **kw):
    data = {"title": "새 제목", "description": "새 설명", "due_date": "2026-11-12", **kw}
    return client.post(f"/subjects/{sid}/tasks/{tid}/edit", data=data, follow_redirects=False)


def _task(db, tid):
    return db.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).rows[0]


def test_creator_edits_everything(world, db):
    _, learner, sid, tid = world
    assert _edit(learner, sid, tid).status_code == 303
    task = _task(db, tid)
    assert (task["title"], task["description"], task["due_date"]) == (
        "새 제목",
        "새 설명",
        "2026-11-12",
    )
    assert "새 제목" in learner.get(f"/subjects/{sid}/tasks/{tid}").text


def test_other_participant_gets_404_and_nothing_changes(world, db):
    owner, _, sid, tid = world
    before = _task(db, tid)
    assert owner.get(f"/subjects/{sid}/tasks/{tid}/edit").status_code == 404
    assert _edit(owner, sid, tid).status_code == 404
    assert owner.post(f"/subjects/{sid}/tasks/{tid}/delete").status_code == 404
    assert _task(db, tid) == before


def test_links_only_for_creator(world):
    owner, learner, sid, tid = world
    assert f"/tasks/{tid}/edit" in learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert f"/tasks/{tid}/delete" not in learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert f"/tasks/{tid}/delete" in learner.get(f"/subjects/{sid}/tasks/{tid}/edit").text
    assert f"/tasks/{tid}/edit" not in owner.get(f"/subjects/{sid}/tasks/{tid}").text


def test_invalid_input_keeps_values(world, db):
    _, learner, sid, tid = world
    r = _edit(learner, sid, tid, title="", description="유지")
    assert r.status_code == 400 and "유지" in r.text
    assert _edit(learner, sid, tid, due_date="2020-01-01").status_code == 400
    assert _edit(learner, sid, tid, due_date="2028-01-01").status_code == 400
    assert _task(db, tid)["title"] == "숙제"


def test_due_date_locked_after_it_passes(world, db, fixed_clock):
    _, learner, sid, tid = world
    db.execute("UPDATE tasks SET due_date = '2026-11-02' WHERE id = ?", (tid,))
    # fixed clock is 2026-11-03 for the creator
    page = learner.get(f"/subjects/{sid}/tasks/{tid}/edit").text
    assert "disabled" in page
    assert _edit(learner, sid, tid).status_code == 400
    assert _task(db, tid)["title"] == "숙제"
    assert _edit(learner, sid, tid, due_date="").status_code == 303
    task = _task(db, tid)
    assert (task["title"], task["due_date"]) == ("새 제목", "2026-11-02")


def test_due_date_editable_on_due_day(world, db):
    _, learner, sid, tid = world
    db.execute("UPDATE tasks SET due_date = '2026-11-03' WHERE id = ?", (tid,))
    assert _edit(learner, sid, tid, due_date="2026-11-05").status_code == 303
    assert _task(db, tid)["due_date"] == "2026-11-05"


def test_delete_needs_confirmation_then_removes_assignments(world, db):
    _, learner, sid, tid = world
    page = learner.get(f"/subjects/{sid}/tasks/{tid}/delete")
    assert page.status_code == 200
    assert _task(db, tid)
    assert db.execute("SELECT COUNT(*) AS n FROM task_assignments").rows[0]["n"] == 1
    r = learner.post(f"/subjects/{sid}/tasks/{tid}/delete", follow_redirects=False)
    assert r.status_code == 303
    assert db.execute("SELECT COUNT(*) AS n FROM tasks").rows[0]["n"] == 0
    assert db.execute("SELECT COUNT(*) AS n FROM task_assignments").rows[0]["n"] == 0
    assert learner.get(f"/subjects/{sid}/tasks/{tid}").status_code == 404


def test_delete_removes_comments_too(world, db, fixed_clock):
    _, learner, sid, tid = world
    db.execute(
        "INSERT INTO task_comments (task_id, user_id, body, created_at) VALUES (?, ?, '글', ?)",
        (tid, uid(db, "나래"), fixed_clock.now().isoformat()),
    )
    r = learner.post(f"/subjects/{sid}/tasks/{tid}/delete", follow_redirects=False)
    assert r.status_code == 303
    assert db.execute("SELECT COUNT(*) AS n FROM tasks").rows[0]["n"] == 0
    assert db.execute("SELECT COUNT(*) AS n FROM task_comments").rows[0]["n"] == 0


def test_delete_refused_once_someone_submitted(world, db, fixed_clock):
    owner, learner, sid, tid = world
    submissions.submit(db, fixed_clock, uid(db, "나래"), sid, tid, "내 글", "")
    page = learner.get(f"/subjects/{sid}/tasks/{tid}/delete").text
    assert "<form" not in page.split("</header>")[-1]
    assert f"/tasks/{tid}/delete" not in learner.get(f"/subjects/{sid}/tasks/{tid}").text
    r = learner.post(f"/subjects/{sid}/tasks/{tid}/delete", follow_redirects=False)
    assert r.status_code == 409
    assert _task(db, tid)
    assert db.execute("SELECT COUNT(*) AS n FROM task_assignments").rows[0]["n"] == 1
    assert db.execute("SELECT COUNT(*) AS n FROM task_submissions").rows[0]["n"] == 1


def test_archived_subject_409(world, db, fixed_clock):
    _, learner, sid, tid = world
    service.archive_subject(db, fixed_clock, sid)
    assert learner.get(f"/subjects/{sid}/tasks/{tid}/edit").status_code == 409
    assert _edit(learner, sid, tid).status_code == 409
    assert learner.get(f"/subjects/{sid}/tasks/{tid}/delete").status_code == 409
    assert learner.post(f"/subjects/{sid}/tasks/{tid}/delete").status_code == 409
    assert _task(db, tid)["title"] == "숙제"


@pytest.mark.parametrize("bad", ["abc", "99999999999999999999", "0", "999"])
@pytest.mark.parametrize("action", ["edit", "delete"])
def test_bad_or_foreign_task_ids_404(world, db, fixed_clock, login_as, bad, action):
    _, learner, sid, tid = world
    other = service.create_subject(db, fixed_clock, uid(db, "나래"), "음악", "learn", "helper")[
        "id"
    ]
    assert learner.get(f"/subjects/{other}/tasks/{tid}/{action}").status_code == 404
    assert learner.post(f"/subjects/{other}/tasks/{tid}/{action}").status_code == 404
    assert learner.get(f"/subjects/{sid}/tasks/{bad}/{action}").status_code == 404
    assert learner.post(f"/subjects/{sid}/tasks/{bad}/{action}").status_code == 404
    assert _task(db, tid)


def _create(client, sid, **kw):
    data = {"title": "질문 숙제", "due_date": "2026-11-12", **kw}
    return client.post(f"/subjects/{sid}/tasks/new", data=data, follow_redirects=False)


def test_migration_adds_nullable_question(world, db):
    _, _, _, tid = world
    assert _task(db, tid)["question"] is None


def test_create_with_and_without_question(world, db):
    _, learner, sid, _ = world
    assert _create(learner, sid, question="  가장 기억에 남는 문장은?  ").status_code == 303
    assert _create(learner, sid, question="   ").status_code == 303
    assert _create(learner, sid).status_code == 303
    rows = db.execute("SELECT question FROM tasks ORDER BY id DESC LIMIT 3").rows
    assert [r["question"] for r in rows] == [None, None, "가장 기억에 남는 문장은?"]


def test_question_length_limit(world, db):
    _, learner, sid, _ = world
    assert _create(learner, sid, question="가" * 200).status_code == 303
    assert _create(learner, sid, question="가" * 201).status_code == 400


def test_question_set_change_clear_before_submission(world, db):
    _, learner, sid, tid = world
    assert (
        _edit(learner, sid, tid, question="무엇을 배웠나요?", question_field="1").status_code == 303
    )
    assert _task(db, tid)["question"] == "무엇을 배웠나요?"
    assert _edit(learner, sid, tid, question="어땠나요?", question_field="1").status_code == 303
    assert _task(db, tid)["question"] == "어땠나요?"
    assert _edit(learner, sid, tid, question="", question_field="1").status_code == 303
    assert _task(db, tid)["question"] is None
    assert _edit(learner, sid, tid, question="가" * 201, question_field="1").status_code == 400


def _submit(db, fixed_clock, sid, tid, uid_):
    submissions.submit(db, fixed_clock, uid_, sid, tid, "했어요", "")


def test_question_locked_after_submission(world, db, fixed_clock):
    _, learner, sid, tid = world
    _edit(learner, sid, tid, question="무엇을 배웠나요?", question_field="1")
    db.execute("UPDATE tasks SET question = '처음' WHERE id = ?", (tid,))
    _submit(db, fixed_clock, sid, tid, uid(db, "나래"))
    assert _edit(learner, sid, tid, question="바뀜", question_field="1").status_code == 400
    assert _task(db, tid)["question"] == "처음"
    page = learner.get(f"/subjects/{sid}/tasks/{tid}/edit").text
    assert 'name="question"' not in page
    assert "처음" in page


def test_question_update_guard_blocks_racing_submission(world, db, fixed_clock, monkeypatch):
    from app.tasks import manage

    _, _, sid, tid = world
    original = manage.has_submissions
    monkeypatch.setattr(manage, "has_submissions", lambda *a: False)
    _submit(db, fixed_clock, sid, tid, uid(db, "나래"))
    with pytest.raises(manage.QuestionLocked):
        manage.update_task(
            db,
            fixed_clock,
            uid(db, "나래"),
            sid,
            tid,
            "숙제",
            "",
            date(2026, 11, 10),
            question="끼어듦",
            change_question=True,
        )
    assert original(db, tid)
    assert _task(db, tid)["question"] is None


def test_other_user_cannot_edit_question(world, db):
    owner, _, sid, tid = world
    assert _edit(owner, sid, tid, question="남의 질문").status_code == 404
    assert _task(db, tid)["question"] is None
