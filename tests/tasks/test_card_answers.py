from datetime import date

import pytest

from app.subjects import members, service
from app.tasks.card_homework import create_card_homework

DUE = date(2026, 11, 10)


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def count(db, table):
    return db.execute(f"SELECT COUNT(*) AS n FROM {table}").rows[0]["n"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    teacher = login_as("가온")
    learner = login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "영어", "learn", "helper")["id"]
    db.execute("UPDATE subjects SET cards_enabled = 1 WHERE id = ?", (sid,))
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    ids = [
        db.execute(
            "INSERT INTO cards (subject_id, front, back, reading, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, 'x') RETURNING id",
            (sid, front, back, reading, uid(db, "가온")),
        ).rows[0]["id"]
        for front, back, reading in (("apple", "비밀사과", "애플"), ("pear", "비밀배", ""))
    ]
    return teacher, learner, sid, ids


def make(db, clock, world, kind):
    _, _, sid, ids = world
    return create_card_homework(db, clock, sid, uid(db, "가온"), kind, ids, DUE)["id"]


def lines(db, tid):
    return [
        int(r["id"])
        for r in db.execute(
            "SELECT id FROM task_cards WHERE task_id = ? ORDER BY position", (tid,)
        ).rows
    ]


def post(learner, sid, tid, answers):
    data = {f"answer_{k}": v for k, v in answers.items()}
    return learner.post(f"/subjects/{sid}/tasks/{tid}/submit", data=data, follow_redirects=False)


def test_screen_shows_mark_and_hides_meaning_for_meaning_homework(world, db, fixed_clock):
    tid = make(db, fixed_clock, world, "meaning")
    _, learner, sid, _ = world
    html = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "카드 2장 · 뜻 적기" in html
    assert "apple" in html and "애플" in html
    assert "비밀사과" not in html and "비밀배" not in html
    assert "다 했어요" not in html and "글이나 링크도" not in html


def test_sentence_screen_shows_meaning(world, db, fixed_clock):
    tid = make(db, fixed_clock, world, "sentence")
    _, learner, sid, _ = world
    html = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "카드 2장 · 문장 쓰기" in html and "비밀사과" in html


@pytest.mark.parametrize("second", ["", "   \n "])
def test_blank_is_not_saved_and_keeps_input(world, db, fixed_clock, second):
    tid = make(db, fixed_clock, world, "meaning")
    _, learner, sid, _ = world
    first, other = lines(db, tid)
    r = post(learner, sid, tid, {first: "사과야", other: second})
    assert r.status_code == 400
    assert "사과야" in r.text and "비어 있는 칸" in r.text
    assert 'aria-invalid="true"' in r.text
    assert count(db, "task_submissions") == 0 and count(db, "task_card_answers") == 0


@pytest.mark.parametrize(("kind", "limit"), [("meaning", 1000), ("sentence", 500)])
def test_length_limits(world, db, fixed_clock, kind, limit):
    tid = make(db, fixed_clock, world, kind)
    _, learner, sid, _ = world
    first, other = lines(db, tid)
    assert post(learner, sid, tid, {first: "가" * (limit + 1), other: "나"}).status_code == 400
    assert count(db, "task_submissions") == 0
    assert post(learner, sid, tid, {first: "가" * limit, other: "나"}).status_code == 303
    assert count(db, "task_card_answers") == 2


def test_unknown_card_is_404_and_saves_nothing(world, db, fixed_clock):
    tid = make(db, fixed_clock, world, "meaning")
    other = make(db, fixed_clock, world, "meaning")
    _, learner, sid, _ = world
    first, second = lines(db, tid)
    foreign = lines(db, other)[0]
    r = post(learner, sid, tid, {first: "a", second: "b", foreign: "c"})
    assert r.status_code == 404
    assert count(db, "task_submissions") == 0 and count(db, "task_card_answers") == 0


def test_resubmit_after_redo_prefills_and_keeps_pairs(world, db, fixed_clock):
    tid = make(db, fixed_clock, world, "sentence")
    teacher, learner, sid, _ = world
    first, second = lines(db, tid)
    assert post(learner, sid, tid, {first: "I eat an apple", second: "A pear"}).status_code == 303
    sub = db.execute("SELECT id FROM task_submissions").rows[0]["id"]
    teacher.post(f"/subjects/{sid}/tasks/{tid}/submissions/{sub}/redo", data={"comment": "더"})
    html = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert ">I eat an apple</textarea>" in html and ">A pear</textarea>" in html
    assert post(learner, sid, tid, {first: "Apple pie", second: "A pear!"}).status_code == 303
    assert count(db, "task_submissions") == 2 and count(db, "task_card_answers") == 4
    html = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "Apple pie" in html and "I eat an apple" in html
    assert "card-answer-front" in html


def test_deleted_card_still_shows_front_and_answer(world, db, fixed_clock):
    tid = make(db, fixed_clock, world, "meaning")
    _, learner, sid, ids = world
    first, second = lines(db, tid)
    post(learner, sid, tid, {first: "사과", second: "배"})
    db.execute("DELETE FROM cards WHERE id = ?", (ids[0],))
    html = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "apple" in html and "사과" in html


def test_card_homework_has_no_question_link_and_rejects_it(world, db, fixed_clock, login_as):
    tid = make(db, fixed_clock, world, "meaning")
    _, _, sid, _ = world
    helper = login_as("다온")
    members.add_member(db, fixed_clock, sid, uid(db, "다온"), "helper")
    url = f"/subjects/{sid}/tasks/{tid}"
    assert f"{url}/question" not in helper.get(url).text
    assert helper.get(f"{url}/question").status_code == 404
    r = helper.post(f"{url}/question", data={"question": "왜?"}, follow_redirects=False)
    assert r.status_code == 404
    assert db.execute("SELECT question FROM tasks WHERE id = ?", (tid,)).rows[0]["question"] is None


def test_card_homework_ignores_link(world, db, fixed_clock):
    tid = make(db, fixed_clock, world, "meaning")
    _, learner, sid, _ = world
    first, other = lines(db, tid)
    data = {f"answer_{first}": "a", f"answer_{other}": "b", "link": "notalink"}
    r = learner.post(f"/subjects/{sid}/tasks/{tid}/submit", data=data, follow_redirects=False)
    assert r.status_code == 303
    assert db.execute("SELECT link FROM task_submissions").rows[0]["link"] == ""


def test_card_homework_shows_others_fold_after_comments_with_creator(
    world, db, fixed_clock, login_as
):
    tid = make(db, fixed_clock, world, "meaning")
    _, learner, sid, _ = world
    login_as("다온")
    members.add_member(db, fixed_clock, sid, uid(db, "다온"), "learner")
    html = learner.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "다른 사람 0 / 1" in html or "다른 사람 0 / 2" in html
    assert "가온이 만듦" in html
    assert html.index('id="comments"') < html.index("다른 사람 0 /")
