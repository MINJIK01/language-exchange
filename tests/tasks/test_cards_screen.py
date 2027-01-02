from datetime import date

import pytest

from app.goals import service as goals
from app.subjects import members, service
from app.tasks.service import create_task
from tests.tasks.test_reviews import state, submit, uid, url


@pytest.fixture
def world(login_as, db, fixed_clock):
    writer = login_as("나래")
    reviewer = login_as("가온")
    outsider = login_as("라온")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "learner")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    task = create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "설명", date(2026, 12, 29))
    aid = db.execute(
        "SELECT id FROM task_assignments WHERE task_id = ? AND user_id = ?",
        (task["id"], uid(db, "나래")),
    ).rows[0]["id"]
    return writer, reviewer, outsider, sid, task["id"], aid


def test_first_card_has_tag_meta_and_edit_link_for_creator(world):
    writer, reviewer, _, sid, tid, _ = world
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "12월 29일(화)까지" in page and "가온이 만듦" in page
    assert f'<a href="/subjects/{sid}/tasks/{tid}/edit">고치기</a>' in page
    assert 'aria-label="더보기"' not in writer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "/delete" not in page


def test_delete_lives_on_edit_screen_with_same_permission(world, db):
    writer, reviewer, outsider, sid, tid, aid = world
    edit = f"/subjects/{sid}/tasks/{tid}/edit"
    assert f"/tasks/{tid}/delete" in reviewer.get(edit).text
    assert writer.get(edit).status_code == 404
    submit(db, aid)
    assert f"/tasks/{tid}/delete" not in reviewer.get(edit).text
    assert reviewer.post(f"/subjects/{sid}/tasks/{tid}/delete").status_code == 409
    assert outsider.get(edit).status_code == 404


def test_review_card_has_one_form_with_two_formactions(world, db):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid, "내 글")
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert page.count('name="comment"') == 1 and page.count('/approve"') == 2
    assert f'formaction="{url(sid, tid, sub, "redo")}"' in page
    assert f'formaction="{url(sid, tid, sub, "approve")}"' in page


def test_redo_without_comment_shows_error_and_keeps_typed_text(world, db):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    r = reviewer.post(url(sid, tid, sub, "redo"), data={"comment": "  "})
    assert r.status_code == 400 and 'role="alert"' in r.text
    assert state(db, aid) == "submitted"
    r = reviewer.post(url(sid, tid, sub, "redo"), data={"comment": "x" * 501})
    assert r.status_code == 400 and "x" * 501 in r.text


def test_card_order_follows_whether_my_card_needs_me(login_as, db, fixed_clock, world):
    writer, reviewer, _, sid, tid, aid = world
    other = login_as("마루")
    members.add_member(db, fixed_clock, sid, uid(db, "마루"), "learner")
    # 마루 is both a submitter and a reviewer
    writer.get(f"/subjects/{sid}/tasks/{tid}")
    submit(db, aid)
    page = other.get(f"/subjects/{sid}/tasks/{tid}").text
    mine = page.index("다 했어요")
    waiting = page.index("formaction")
    assert mine < waiting
    other_aid = db.execute(
        "SELECT id FROM task_assignments WHERE user_id = ?", (uid(db, "마루"),)
    ).rows[0]["id"]
    submit(db, other_aid, "마루의 글")
    page = other.get(f"/subjects/{sid}/tasks/{tid}").text
    assert page.index("확인 기다림") < page.index("formaction")


def test_submitter_sees_others_folded_with_count(world, db):
    writer, _, _, sid, tid, aid = world
    submit(db, aid)
    page = writer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "확인 기다림" in page and "formaction" not in page


def test_outsider_and_foreign_submission_are_404(world, db):
    _, reviewer, outsider, sid, tid, aid = world
    sub = submit(db, aid)
    assert outsider.get(f"/subjects/{sid}/tasks/{tid}").status_code == 404
    assert outsider.post(url(sid, tid, sub, "approve")).status_code == 404
    assert reviewer.post(url(sid, tid, sub + 99, "approve")).status_code == 404


def test_achievement_screen_uses_same_cards(login_as, db, fixed_clock):
    a = login_as("가온")
    b = login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "learner")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    goals.replace_goal(
        db, fixed_clock, uid(db, "가온"), sid, goals.GoalInput("책 끝내기", None, None, None)
    )
    gid = goals.current_goal(db, sid)["id"]
    path = f"/subjects/{sid}/goals/{gid}/achievement"
    b.post(path, data={"body": "다 읽었어요"})
    page = a.get(path).text
    base = f"/subjects/{sid}/goals/{gid}/achievements"
    assert page.count("formaction") == 2 and f'formaction="{base}/' in page
    assert "달성 확인" in page and "내가 제출한 글" in page
    sub = db.execute("SELECT id FROM goal_achievement_submissions").rows[0]["id"]
    r = a.post(f"{base}/{sub}/redo", data={"comment": " ", "body": ""})
    assert r.status_code == 400 and 'role="alert"' in r.text
    assert b.get(path).status_code == 200


def test_first_card_drops_creator_and_joins_range_in_one_small_line(login_as, db, fixed_clock):
    teacher = login_as("가온")
    login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "책", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    goals.replace_goal(
        db, fixed_clock, uid(db, "가온"), sid, goals.validate_goal("책 끝내기", "", "300", "쪽")
    )
    task = create_task(
        db, fixed_clock, uid(db, "가온"), sid, "읽기", "공책에 쓰세요", date(2026, 12, 28), 99, 124
    )
    aid = db.execute(
        "SELECT id FROM task_assignments WHERE task_id = ? AND user_id = ?",
        (task["id"], uid(db, "나래")),
    ).rows[0]["id"]
    submit(db, aid)
    page = teacher.get(f"/subjects/{sid}/tasks/{task['id']}").text
    assert "12월 28일(월)까지</span> · 99~124쪽 · 공책에 쓰세요</p>" in page
    assert page.count("가온이 만듦") == 1
    assert page.index("가온이 만듦") > page.index("나래")


def test_creator_sits_at_bottom_of_people_card_without_reviews(world):
    _, reviewer, _, sid, tid, _ = world
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert page.count("가온이 만듦") == 1
    assert page.index('class="made-by"') > page.index("나래")
