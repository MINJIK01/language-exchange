from datetime import date

import pytest

from app.subjects import members, service
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    owner = login_as("가온")
    learner = login_as("나래")
    login_as("마루")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    tid = create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 10))["id"]
    return owner, learner, sid, tid


def _submit(client, sid, tid, body="내 글", link=""):
    return client.post(
        f"/subjects/{sid}/tasks/{tid}/submit",
        data={"body": body, "link": link},
        follow_redirects=False,
    )


def _state(db):
    return db.execute(
        "SELECT a.status, a.first_submitted_on, (SELECT COUNT(*) FROM task_submissions) AS n"
        " FROM task_assignments a WHERE a.user_id = ?",
        (uid(db, "나래"),),
    ).rows[0]


def test_submit_then_resubmit_keeps_history(world, db):
    _, learner, sid, tid = world
    assert _submit(learner, sid, tid, "첫 글").status_code == 303
    s = _state(db)
    assert (s["status"], s["n"]) == ("submitted", 1)
    assert _submit(learner, sid, tid, "둘째 글").status_code == 303
    assert _state(db)["n"] == 2
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "첫 글" in page and "둘째 글" in page


def test_redo_can_resubmit(world, db):
    _, learner, sid, tid = world
    _submit(learner, sid, tid)
    db.execute("UPDATE task_assignments SET status = 'redo'")
    assert _submit(learner, sid, tid, "다시").status_code == 303
    assert _state(db)["status"] == "submitted"


def test_approved_is_rejected_and_nothing_changes(world, db):
    _, learner, sid, tid = world
    _submit(learner, sid, tid)
    db.execute("UPDATE task_assignments SET status = 'approved'")
    assert _submit(learner, sid, tid, "또").status_code == 409
    s = _state(db)
    assert (s["status"], s["n"]) == ("approved", 1)


def test_unassigned_participant_gets_404(world, db):
    owner, _, sid, tid = world
    assert _submit(owner, sid, tid).status_code == 404
    assert _state(db)["n"] == 0


def test_bad_task_id_404(world):
    _, learner, sid, _ = world
    assert _submit(learner, sid, "abc").status_code == 404
    assert _submit(learner, sid, 999).status_code == 404


@pytest.mark.parametrize(
    "body,link",
    [
        ("가" * 5001, ""),
        ("a\x00b", ""),
        ("글", "ftp://example.com/x"),
        ("글", "javascript:alert(1)"),
        ("글", "https://a.com https://b.com"),
    ],
)
def test_invalid_input_keeps_form(world, db, body, link):
    _, learner, sid, tid = world
    r = _submit(learner, sid, tid, body, link)
    assert r.status_code == 400
    assert 'role="alert"' in r.text
    assert body.replace("\x00", "") in r.text or not body
    assert _state(db)["n"] == 0


def test_valid_limits_and_link_attributes(world, db):
    _, learner, sid, tid = world
    assert _submit(learner, sid, tid, "가" * 5000, "https://example.com/a").status_code == 303
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert 'href="https://example.com/a" target="_blank" rel="noopener noreferrer"' in page


def test_late_days_and_first_date_fixed(world, db, fixed_clock):
    from datetime import timedelta

    _, learner, sid, tid = world
    fixed_clock.advance(timedelta(days=10))  # 2026-11-13, three days after due
    _submit(learner, sid, tid)
    first = _state(db)["first_submitted_on"]
    assert "3일 늦게 제출" in learner.get(f"/subjects/{sid}/tasks/{tid}").text
    fixed_clock.advance(timedelta(days=1))
    _submit(learner, sid, tid, "또")
    assert _state(db)["first_submitted_on"] == first


def test_script_in_body_is_escaped(world):
    _, learner, sid, tid = world
    _submit(learner, sid, tid, "<script>alert(1)</script>")
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "<script>alert" not in page and "&lt;script&gt;" in page


def test_archived_subject_409(world, db, fixed_clock):
    _, learner, sid, tid = world
    service.archive_subject(db, fixed_clock, sid)
    assert _submit(learner, sid, tid).status_code == 409


def _ask(db, tid, question):
    db.execute("UPDATE tasks SET question = ? WHERE id = ?", (question, tid))


def _rows(db):
    return db.execute("SELECT body, link FROM task_submissions").rows


def test_empty_submission_without_question(world, db):
    _, learner, sid, tid = world
    assert _submit(learner, sid, tid, "  ", "").status_code == 303
    assert [dict(r) for r in _rows(db)] == [{"body": "", "link": None}]
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "다 했다고 표시했어요" in page and "soft" in page


def test_body_only_and_link_only(world, db):
    _, learner, sid, tid = world
    _submit(learner, sid, tid, "글만", "")
    _submit(learner, sid, tid, "", "https://example.com/a")
    assert [(r["body"], r["link"]) for r in _rows(db)] == [
        ("글만", None),
        ("", "https://example.com/a"),
    ]


def test_bad_link_keeps_body_and_opens_fold(world, db):
    _, learner, sid, tid = world
    r = _submit(learner, sid, tid, "남길 글", "ftp://x")
    assert r.status_code == 400 and "남길 글" in r.text
    assert '<details class="quiet" open>' in r.text
    assert _rows(db) == []


@pytest.mark.parametrize("body", ["", "   \n"])
def test_question_requires_answer(world, db, body):
    _, learner, sid, tid = world
    _ask(db, tid, "가장 좋았던 문장은?")
    r = _submit(learner, sid, tid, body, "https://example.com/k")
    assert r.status_code == 400
    assert "질문에 답을 적어 주세요." in r.text and "https://example.com/k" in r.text
    assert _rows(db) == []


def test_question_added_after_form_opened(world, db):
    _, learner, sid, tid = world
    assert "다 했어요" in learner.get(f"/subjects/{sid}/tasks/{tid}").text
    _ask(db, tid, "무엇을 했나요?")
    assert _submit(learner, sid, tid, "").status_code == 400
    assert _rows(db) == []
    assert _submit(learner, sid, tid, "답").status_code == 303


def test_question_shown_and_wraps(world, db):
    _, learner, sid, tid = world
    _ask(db, tid, "가" * 200)
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "가" * 200 in page and "가온의 질문" in page
    assert "질문: " not in page
    assert "overflow-wrap: anywhere" in learner.get("/static/style.css").text


def test_waiting_resubmit_is_inside_fold(world, db):
    _, learner, sid, tid = world
    _submit(learner, sid, tid, "", "")
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    form = page[page.index("<details", page.index('action="/subjects')) :]
    assert "다시 제출하기" in form and ">다 했어요<" not in page


def test_first_submit_hides_mine_title_and_has_done_button_with_note_fold(world, db):
    _, learner, sid, tid = world
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "내가 제출한 글" not in page and "아직 제출한 글이 없어요." not in page
    form = page[page.index('<form id="submit-form"') :]
    assert form.index("다 했어요") < form.index("글이나 링크도 남기기") < form.index("제출하기")
    assert 'form="submit-form"' in form
    r = learner.post(
        f"/subjects/{sid}/tasks/{tid}/submit", data={"body": "펼친 글"}, follow_redirects=False
    )
    assert r.status_code == 303 and _rows(db)[0]["body"] == "펼친 글"


def test_question_box_and_reviewer_still_sees_question(world, db):
    owner, learner, sid, tid = world
    _ask(db, tid, "무엇을 했나요?")
    assert 'class="question-label"' in learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "질문: 무엇을 했나요?" in owner.get(f"/subjects/{sid}/tasks/{tid}").text


def test_waiting_with_question_folds_resubmit(world, db):
    _, learner, sid, tid = world
    _ask(db, tid, "무엇을 했나요?")
    _submit(learner, sid, tid, "답")
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert '<details class="quiet">' in page and "답 고쳐서 다시 제출하기" in page


def test_submitted_note_and_link_are_filled_for_editing(world, db):
    _, learner, sid, tid = world
    _submit(learner, sid, tid, "낸 글", "https://example.com/a")
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "고쳐서 다시 제출하기" in page and "글이나 링크도 남기기" not in page
    assert ">낸 글</textarea>" in page and 'value="https://example.com/a"' in page


def test_done_without_note_keeps_add_note_and_empty_fields(world, db):
    _, learner, sid, tid = world
    _submit(learner, sid, tid, "", "")
    page = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "글이나 링크도 남기기" in page and "고쳐서 다시 제출하기" not in page
    assert "></textarea>" in page
