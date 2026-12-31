from datetime import date

from app.subjects import members, service
from app.tasks.service import create_task
from tests.subjects.test_detail_tasks import uid


def _fabs(text):
    return text.count('class="fab"')


def test_list_has_one_fab_when_subjects_exist(login_as, db, fixed_clock):
    c = login_as("가온")
    service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")
    text = c.get("/subjects").text
    assert _fabs(text) == 1
    assert 'class="fab" href="/subjects/new"' in text
    assert "has-fab" in text and "title-row" not in text
    assert 'class="btn"' not in text


def test_list_empty_has_text_button_only(login_as):
    c = login_as("가온")
    text = c.get("/subjects").text
    assert _fabs(text) == 0
    assert text.count('class="btn" href="/subjects/new"') == 1


def test_detail_fab_only_on_tasks_tab_with_tasks(login_as, db, fixed_clock):
    c = login_as("가온")
    login_as("나래")
    me = uid(db, "가온")
    sid = service.create_subject(db, fixed_clock, me, "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    empty = c.get(f"/subjects/{sid}").text
    assert _fabs(empty) == 0 and "empty-card" in empty and 'class="pill"' in empty
    create_task(db, fixed_clock, me, sid, "문제", "", date(2026, 11, 4))
    text = c.get(f"/subjects/{sid}").text
    assert _fabs(text) == 1
    assert f'class="fab" href="/subjects/{sid}/tasks/new"' in text
    assert 'class="pill"' not in text and "group-action" not in text
    assert _fabs(c.get(f"/subjects/{sid}?tab=members").text) == 0
