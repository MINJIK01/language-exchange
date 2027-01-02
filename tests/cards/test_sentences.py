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
    student = login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "영어", "learn", "helper")["id"]
    db.execute("UPDATE subjects SET cards_enabled = 1 WHERE id = ?", (sid,))
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    cid = db.execute(
        "INSERT INTO cards (subject_id, front, back, created_by, created_at)"
        " VALUES (?, 'apple', '사과', ?, '2026-11-01T00:00:00+00:00') RETURNING id",
        (sid, uid(db, "가온")),
    ).rows[0]["id"]
    return teacher, student, sid, cid


def write(db, clock, world, text, action="approve", kind="sentence"):
    teacher, student, sid, cid = world
    tid = create_card_homework(db, clock, sid, uid(db, "가온"), kind, [cid], DUE)["id"]
    line = db.execute("SELECT id FROM task_cards WHERE task_id = ?", (tid,)).rows[0]["id"]
    student.post(f"/subjects/{sid}/tasks/{tid}/submit", data={f"answer_{line}": text})
    sub = db.execute("SELECT MAX(id) AS id FROM task_submissions").rows[0]["id"]
    if action:
        teacher.post(f"/subjects/{sid}/tasks/{tid}/submissions/{sub}/{action}", data={})
    return tid


def page(world, query=""):
    _, student, sid, cid = world
    return student.get(f"/subjects/{sid}/cards/{cid}{query}").text


def test_no_block_without_sentences(world, db, fixed_clock):
    write(db, fixed_clock, world, "unchecked", action=None)
    write(db, fixed_clock, world, "redo", action="redo")
    assert "sentence-list" not in page(world)


def test_only_confirmed_sentences_shown(world, db, fixed_clock):
    write(db, fixed_clock, world, "I ate an apple.")
    write(db, fixed_clock, world, "hidden one", action=None)
    write(db, fixed_clock, world, "meaning answer", kind="meaning")
    html = page(world)
    assert "I ate an apple." in html and "나래" in html
    assert "hidden one" not in html and "meaning answer" not in html


def test_five_sentences_all_shown_without_fold(world, db, fixed_clock):
    for i in range(1, 6):
        write(db, fixed_clock, world, f"sentence {i}")
    html = page(world)
    assert "peek-more" not in html
    assert "sentence 1" in html


def test_six_sentences_fold_after_four(world, db, fixed_clock):
    for i in range(1, 7):
        write(db, fixed_clock, world, f"sentence {i}")
    html = page(world)
    assert "peek-more" in html and 'peek-more" open' not in html
    assert "sentence 1" in html
    assert "?sentences=all" not in html
    assert 'class="btn btn-secondary"' not in html
    assert '<details class="peek-more" open>' in page(world, "?sentences=all")


def test_sentence_stays_after_writer_leaves(world, db, fixed_clock):
    _, _, sid, _ = world
    write(db, fixed_clock, world, "still here")
    members.remove_member(db, fixed_clock, sid, uid(db, "가온"), uid(db, "나래"))
    html = world[0].get(f"/subjects/{sid}/cards/{world[3]}").text
    assert "still here" in html


def test_sentence_gone_with_task(world, db, fixed_clock):
    tid = write(db, fixed_clock, world, "temp")
    db.execute("DELETE FROM task_card_answers")
    db.execute("DELETE FROM task_reviews")
    db.execute("DELETE FROM task_submissions")
    db.execute("DELETE FROM task_cards WHERE task_id = ?", (tid,))
    db.execute("DELETE FROM task_assignments")
    db.execute("DELETE FROM tasks WHERE id = ?", (tid,))
    assert "sentence-list" not in page(world)
