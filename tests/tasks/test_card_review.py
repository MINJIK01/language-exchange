from datetime import date

import pytest

from app.subjects import members, service
from app.tasks.card_homework import create_card_homework

DUE = date(2026, 11, 10)


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    teacher = login_as("가온")
    first = login_as("나래")
    second = login_as("다온")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "영어", "learn", "helper")["id"]
    db.execute("UPDATE subjects SET cards_enabled = 1 WHERE id = ?", (sid,))
    for name in ("나래", "다온"):
        members.add_member(db, fixed_clock, sid, uid(db, name), "learner")
    ids = [
        db.execute(
            "INSERT INTO cards (subject_id, front, back, reading, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, 'x') RETURNING id",
            (sid, front, back, reading, uid(db, "가온")),
        ).rows[0]["id"]
        for front, back, reading in (("apple", "", "애플"), ("pear", "배", ""))
    ]
    return teacher, first, second, sid, ids


def make(db, clock, world, kind):
    sid, ids = world[3], world[4]
    return create_card_homework(db, clock, sid, uid(db, "가온"), kind, ids, DUE)["id"]


def submit(db, client, sid, tid, texts):
    lines = [
        r["id"]
        for r in db.execute(
            "SELECT id FROM task_cards WHERE task_id = ? ORDER BY position", (tid,)
        ).rows
    ]
    r = client.post(
        f"/subjects/{sid}/tasks/{tid}/submit",
        data={f"answer_{k}": v for k, v in zip(lines, texts, strict=True)},
        follow_redirects=False,
    )
    assert r.status_code == 303
    return db.execute("SELECT MAX(id) AS id FROM task_submissions").rows[0]["id"]


def act(client, sid, tid, sub, action, comment=""):
    return client.post(
        f"/subjects/{sid}/tasks/{tid}/submissions/{sub}/{action}",
        data={"comment": comment},
        follow_redirects=False,
    )


def card(db, card_id):
    return db.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).rows[0]


def test_approve_fills_empty_card_by_writer(world, db, fixed_clock):
    teacher, first, _, sid, ids = world
    tid = make(db, fixed_clock, world, "meaning")
    sub = submit(db, first, sid, tid, ["사과", "새 배"])
    assert act(teacher, sid, tid, sub, "approve").status_code == 303
    apple, pear = card(db, ids[0]), card(db, ids[1])
    assert apple["back"] == "사과" and apple["filled_by"] == uid(db, "나래")
    assert apple["filled_at"] == fixed_clock.now().isoformat()
    assert pear["back"] == "배" and pear["filled_by"] is None


def test_first_confirmed_answer_wins(world, db, fixed_clock):
    teacher, first, second, sid, ids = world
    tid = make(db, fixed_clock, world, "meaning")
    one = submit(db, first, sid, tid, ["사과", "a"])
    two = submit(db, second, sid, tid, ["능금", "b"])
    act(teacher, sid, tid, two, "approve")
    act(teacher, sid, tid, one, "approve")
    assert card(db, ids[0])["back"] == "능금"
    assert card(db, ids[0])["filled_by"] == uid(db, "다온")
    status = db.execute("SELECT status FROM task_assignments WHERE user_id = ?", (uid(db, "나래"),))
    assert status.rows[0]["status"] == "approved"


def test_filled_before_confirm_keeps_card(world, db, fixed_clock):
    teacher, first, _, sid, ids = world
    tid = make(db, fixed_clock, world, "meaning")
    sub = submit(db, first, sid, tid, ["사과", "a"])
    db.execute("UPDATE cards SET back = '먼저' WHERE id = ?", (ids[0],))
    assert act(teacher, sid, tid, sub, "approve").status_code == 303
    assert card(db, ids[0])["back"] == "먼저" and card(db, ids[0])["filled_by"] is None


def test_deleted_card_does_not_block_confirm(world, db, fixed_clock):
    teacher, first, _, sid, ids = world
    tid = make(db, fixed_clock, world, "meaning")
    sub = submit(db, first, sid, tid, ["사과", "a"])
    db.execute("DELETE FROM cards WHERE id = ?", (ids[0],))
    assert act(teacher, sid, tid, sub, "approve").status_code == 303
    assert db.execute("SELECT COUNT(*) AS n FROM task_reviews").rows[0]["n"] == 1


def test_redo_and_sentence_leave_cards(world, db, fixed_clock):
    teacher, first, _, sid, ids = world
    tid = make(db, fixed_clock, world, "meaning")
    sub = submit(db, first, sid, tid, ["사과", "a"])
    act(teacher, sid, tid, sub, "redo", "다시")
    assert card(db, ids[0])["back"] == ""
    tid = make(db, fixed_clock, world, "sentence")
    sub = submit(db, first, sid, tid, ["I eat an apple", "x"])
    act(teacher, sid, tid, sub, "approve")
    assert card(db, ids[0])["back"] == ""


def test_fill_sends_no_card_notice(world, db, fixed_clock):
    teacher, first, _, sid, ids = world
    tid = make(db, fixed_clock, world, "meaning")
    sub = submit(db, first, sid, tid, ["사과", "a"])
    act(teacher, sid, tid, sub, "approve")
    assert db.execute("SELECT COUNT(*) AS n FROM card_notice_log").rows[0]["n"] == 0


def test_review_screen_shows_cards_and_meaning_notes(world, db, fixed_clock):
    teacher, first, _, sid, _ = world
    tid = make(db, fixed_clock, world, "meaning")
    submit(db, first, sid, tid, ["사과", "새 배"])
    html = teacher.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "애플" in html and "카드에 뜻이 없어요. 확인하면 이 답이 카드의 뜻이 돼요." in html
    assert "카드의 뜻: 배" in html


def test_unsubmitted_learner_does_not_see_meaning_notes(world, db, fixed_clock):
    _, first, second, sid, _ = world
    tid = make(db, fixed_clock, world, "meaning")
    submit(db, first, sid, tid, ["사과", "새 배"])
    html = second.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "카드의 뜻:" not in html and "카드에 뜻이 없어요" not in html


def test_sentence_review_has_no_meaning_note(world, db, fixed_clock):
    teacher, first, _, sid, _ = world
    tid = make(db, fixed_clock, world, "sentence")
    submit(db, first, sid, tid, ["a sentence", "b sentence"])
    html = teacher.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "카드의 뜻:" not in html and "카드에 뜻이 없어요" not in html


def test_submit_after_approved_is_409_even_if_blank(world, db, fixed_clock):
    teacher, first, _, sid, _ = world
    tid = make(db, fixed_clock, world, "meaning")
    sub = submit(db, first, sid, tid, ["사과", "a"])
    act(teacher, sid, tid, sub, "approve")
    r = first.post(f"/subjects/{sid}/tasks/{tid}/submit", data={}, follow_redirects=False)
    assert r.status_code == 409
