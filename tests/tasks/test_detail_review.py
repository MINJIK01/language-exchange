import re

from tests.tasks.test_reviews import submit, uid, world  # noqa: F401


def test_review_card_is_lean_and_not_late(world, db):  # noqa: F811
    _, reviewer, _, sid, tid, aid = world
    submit(db, aid)
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "확인 기다림" not in page and "늦게" not in page
    assert 'placeholder="한마디 (다시 해 줘는 꼭 적어 주세요)"' in page
    assert re.search(r'<textarea[^>]*name="comment"[^>]*rows="1"', page)
    assert len(re.findall(r'<button class="btn"[ >]', page)) == 1
    assert "아직 안 한 사람 1명" in page


def test_late_shown_next_to_name(world, db):  # noqa: F811
    _, reviewer, _, sid, tid, aid = world
    submit(db, aid)
    db.execute("UPDATE tasks SET due_date = '2026-11-01' WHERE id = ?", (tid,))
    db.execute("UPDATE task_assignments SET first_submitted_on = '2026-11-03' WHERE id = ?", (aid,))
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "2일 늦게" in page


def test_all_others_in_gives_confirmed_line(world, db):  # noqa: F811
    _, reviewer, _, sid, tid, aid = world
    submit(db, aid)
    other = db.execute(
        "SELECT id FROM task_assignments WHERE task_id = ? AND id != ?", (tid, aid)
    ).rows[0]["id"]
    db.execute("UPDATE task_assignments SET status = 'approved' WHERE id = ?", (other,))
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "확인한 사람 1명" in page


def test_nothing_waiting_keeps_open_card(world, db):  # noqa: F811
    _, reviewer, _, sid, tid, _ = world
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "아직 안 한 사람" not in page
    assert "나래" in page and "마루" in page
