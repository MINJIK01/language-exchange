import re
from datetime import date

import pytest

from app.subjects import members, service
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    teacher = login_as("가온")
    learner = login_as("나래")
    other = login_as("마루")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    members.add_member(db, fixed_clock, sid, uid(db, "마루"), "learner")
    tid = create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 10))["id"]
    return teacher, learner, other, sid, tid


def _get(client, sid, tid, query=""):
    return client.get(f"/subjects/{sid}/tasks/{tid}{query}").text


def _green_buttons(html):
    buttons = re.findall(r'<button class="([^"]*)"', html)
    return [b for b in buttons if "btn" in b.split() and "btn-secondary" not in b.split()]


def _menu(html):
    match = re.search(r'<div class="menu">(.*?)</div>', html, re.S)
    return re.findall(r"<a href=\"([^\"]*)\"[^>]*>([^<]*)</a>", match.group(1)) if match else []


def test_normal_task_menu_has_only_edit_for_creator(world):
    teacher, learner, _, sid, tid = world
    assert [label for _, label in _menu(_get(teacher, sid, tid))][0] == "고치기"
    assert "더보기" not in _get(learner, sid, tid)
    assert "/edit" not in _get(learner, sid, tid)


def test_menu_width_and_escape_focus():
    css = open("app/core/static/style.css", encoding="utf8").read()
    assert "width: max-content;" in css.split(".menu {")[1].split("}")[0]
    js = open("app/core/static/nav.js", encoding="utf8").read()
    assert "closeMenus(null, true)" in js and "summary.focus()" in js


def test_one_green_button_before_and_after_submitting(world, db):
    _, learner, _, sid, tid = world
    assert len(_green_buttons(_get(learner, sid, tid))) == 1
    learner.post(f"/subjects/{sid}/tasks/{tid}/submit", data={"body": "내 글", "link": ""})
    after = _get(learner, sid, tid)
    assert len(_green_buttons(after)) <= 1
    assert "확인 기다림" in after and "내 글" in after
    db.execute(
        "UPDATE task_assignments SET status = 'approved' WHERE user_id = ?", (uid(db, "나래"),)
    )
    approved = _get(learner, sid, tid)
    assert _green_buttons(approved) == [] and "확인됨" in approved


def test_due_text_is_yellow_today_and_red_when_missed(world, db):
    _, learner, _, sid, tid = world
    assert "due-" not in _get(learner, sid, tid).split("task-meta")[1].split("</p>")[0]
    db.execute("UPDATE tasks SET due_date = '2026-11-03'")
    assert '<span class="due-today">오늘까지</span>' in _get(learner, sid, tid)
    db.execute("UPDATE tasks SET due_date = '2026-11-01'")
    assert 'class="due-missed"' in _get(learner, sid, tid)


def test_others_line_counts_submitted_and_is_absent_alone(world, db):
    _, learner, _, sid, tid = world
    page = _get(learner, sid, tid)
    assert "다른 사람 0 / 1" in page and "가온이 만듦" in page
    db.execute("DELETE FROM task_assignments WHERE user_id != ?", (uid(db, "나래"),))
    assert "다른 사람" not in _get(learner, sid, tid)


def test_comments_open_by_link_and_after_posting(world):
    teacher, _, _, sid, tid = world
    closed = _get(teacher, sid, tid)
    assert re.search(r'<details class="fold-line" id="comments">', closed)
    assert re.search(
        r'<details class="fold-line" id="comments" open>', _get(teacher, sid, tid, "?open=comments")
    )
    bad = teacher.post(f"/subjects/{sid}/tasks/{tid}/comments", data={"body": ""})
    assert 'id="comments" open' in bad.text
    r = teacher.post(
        f"/subjects/{sid}/tasks/{tid}/comments", data={"body": "안녕"}, follow_redirects=False
    )
    assert r.headers["location"].endswith("?open=comments#comments")


@pytest.mark.parametrize("lang", ["ko", "zh", "en"])
def test_renders_in_three_languages(world, db, lang):
    teacher, learner, _, sid, tid = world
    db.execute("UPDATE users SET lang = ?", (lang,))
    for client in (teacher, learner):
        r = client.get(f"/subjects/{sid}/tasks/{tid}")
        assert r.status_code == 200 and f'<html lang="{lang}">' in r.text
