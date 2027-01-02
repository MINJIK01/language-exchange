import re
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
    outsider = login_as("마루")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    tid = create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 10))["id"]
    return owner, learner, outsider, sid, tid


def _post(client, sid, tid, body):
    return client.post(
        f"/subjects/{sid}/tasks/{tid}/comments", data={"body": body}, follow_redirects=False
    )


def _page(client, sid, tid):
    return client.get(f"/subjects/{sid}/tasks/{tid}")


def _count(db):
    return db.execute("SELECT COUNT(*) AS n FROM task_comments").rows[0]["n"]


def test_comments_listed_oldest_first_with_count(world):
    owner, learner, _, sid, tid = world
    assert "댓글" in _page(owner, sid, tid).text
    assert "댓글 0" not in _page(owner, sid, tid).text
    r = _post(owner, sid, tid, "첫 글")
    assert r.status_code == 303
    assert r.headers["location"] == f"/subjects/{sid}/tasks/{tid}?open=comments#comments"
    _post(learner, sid, tid, "둘째 글")
    html = _page(owner, sid, tid).text
    assert "댓글 2" in html
    assert html.index("첫 글") < html.index("둘째 글")
    assert "가온" in html and "나래" in html


@pytest.mark.parametrize("body", ["", "   \n ", "a" * 501, "a\x01b", "\u200b\u200b"])
def test_invalid_comment_keeps_text(world, db, body):
    owner, _, _, sid, tid = world
    r = _post(owner, sid, tid, body)
    assert r.status_code == 400
    assert 'role="alert"' in r.text
    assert _count(db) == 0
    if body.strip() and "\x01" not in body:
        assert body in r.text


def test_limit_and_newline_saved(world, db):
    owner, _, _, sid, tid = world
    assert _post(owner, sid, tid, "a" * 500).status_code == 303
    assert _post(owner, sid, tid, "줄1\r\n줄2").status_code == 303
    assert _count(db) == 2
    assert "줄1\n줄2" in _page(owner, sid, tid).text


def test_html_and_url_escaped_without_link(world):
    owner, _, _, sid, tid = world
    _post(owner, sid, tid, "<script>alert(1)</script> https://example.com/a")
    html = _page(owner, sid, tid).text
    assert "&lt;script&gt;" in html
    assert "<script>alert" not in html
    assert 'href="https://example.com' not in html


def test_delete_own_twice_and_others_404(world, db):
    owner, learner, _, sid, tid = world
    _post(owner, sid, tid, "가온 글")
    _post(learner, sid, tid, "나래 글")
    mine, theirs = [r["id"] for r in db.execute("SELECT id FROM task_comments ORDER BY id").rows]
    url = f"/subjects/{sid}/tasks/{tid}/comments/%d/delete"
    assert learner.post(url % mine).status_code == 404
    first = learner.post(url % theirs, follow_redirects=False)
    assert first.status_code == 303
    assert first.headers["location"].endswith(f"/tasks/{tid}?open=comments#comments")
    again = learner.post(url % theirs, follow_redirects=False)
    assert again.status_code == 303
    assert _count(db) == 1


def test_comment_of_other_task_is_404(world, db, fixed_clock):
    owner, _, _, sid, tid = world
    other = create_task(db, fixed_clock, uid(db, "가온"), sid, "다른", "", date(2026, 11, 10))["id"]
    _post(owner, sid, other, "글")
    cid = db.execute("SELECT id FROM task_comments").rows[0]["id"]
    r = owner.post(f"/subjects/{sid}/tasks/{tid}/comments/{cid}/delete")
    assert r.status_code == 404
    assert _count(db) == 1


def test_archived_reads_but_not_writes(world, db, fixed_clock):
    owner, _, _, sid, tid = world
    _post(owner, sid, tid, "남은 글")
    db.execute("UPDATE subjects SET archived_at = ? WHERE id = ?", ("2026-12-01T00:00:00", sid))
    page = _page(owner, sid, tid)
    assert "남은 글" in page.text
    assert "/comments" not in page.text
    assert _post(owner, sid, tid, "새 글").status_code == 409
    cid = db.execute("SELECT id FROM task_comments").rows[0]["id"]
    assert owner.post(f"/subjects/{sid}/tasks/{tid}/comments/{cid}/delete").status_code == 409
    assert _count(db) == 1


def test_non_participant_404(world):
    owner, _, outsider, sid, tid = world
    _post(owner, sid, tid, "글")
    assert _page(outsider, sid, tid).status_code == 404
    assert _post(outsider, sid, tid, "x").status_code == 404
    assert outsider.post(f"/subjects/{sid}/tasks/{tid}/comments/1/delete").status_code == 404


def test_leaver_comment_keeps_name(world, db, fixed_clock):
    owner, learner, _, sid, tid = world
    _post(learner, sid, tid, "떠난 사람의 글")
    db.execute(
        "UPDATE subject_members SET left_at = ? WHERE subject_id = ? AND user_id = ?",
        ("2026-12-01T00:00:00", sid, uid(db, "나래")),
    )
    html = _page(owner, sid, tid).text
    assert "떠난 사람의 글" in html and "나래" in html


def test_more_than_twenty_folds_oldest(world):
    owner, _, _, sid, tid = world
    for i in range(21):
        _post(owner, sid, tid, f"글번호{i:02d}끝")
    html = _page(owner, sid, tid).text
    assert "이전 댓글 1개" in html
    assert "글번호00끝" in html  # inside the fold
    assert len(re.findall(r'class="comment"', html)) == 21
    assert html.index("이전 댓글 1개") < html.index("글번호00끝") < html.index("글번호01끝")


def test_comment_does_not_change_task(world, db):
    owner, learner, _, sid, tid = world
    before = (
        db.execute("SELECT * FROM tasks").rows,
        db.execute("SELECT * FROM task_assignments").rows,
    )
    _post(learner, sid, tid, "글")
    after = (
        db.execute("SELECT * FROM tasks").rows,
        db.execute("SELECT * FROM task_assignments").rows,
    )
    assert before == after


def test_css_wraps_long_text(world):
    owner, _, _, _, _ = world
    css = owner.get("/static/style.css").text
    body = re.search(r"\.comment-body\s*\{[^}]*\}", css).group(0)
    assert "white-space: pre-wrap" in body and "overflow-wrap: anywhere" in body


def test_keys_in_all_languages():
    import tomllib
    from pathlib import Path

    base = Path("app/core/i18n")
    keys = [
        set(tomllib.loads((base / f"{n}.toml").read_text())["tasks"]["comments"])
        for n in ("ko", "zh", "en")
    ]
    assert keys[0] == keys[1] == keys[2] and keys[0]
