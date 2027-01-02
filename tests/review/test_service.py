from datetime import timedelta

import pytest

from app.cards import service as cards
from app.review import service as review
from app.subjects import members
from app.subjects import service as subjects


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    login_as("가온")
    login_as("나래")
    a, b = uid(db, "가온"), uid(db, "나래")
    s = subjects.create_subject(
        db, fixed_clock, a, "중국어", "learn", "learner", cards_enabled=True
    )
    members.add_member(db, fixed_clock, s["id"], b, "helper")
    return s["id"], a, b


def add(db, clock, sid, uid_, n, back="뜻"):
    ids = []
    for i in range(n):
        clock.advance(timedelta(seconds=1))
        ids.append(
            cards.add_card(
                db, clock, sid, uid_, f"{sid}-{clock.now().timestamp()}-{i}", back
            ).card_id
        )
    return ids


def progress(db, a, cid):
    rows = db.execute(
        "SELECT * FROM card_progress WHERE user_id = ? AND card_id = ?", (a, cid)
    ).rows
    return rows[0] if rows else None


def test_ten_new_cards_across_subjects(db, fixed_clock, world):
    sid, a, _ = world
    s2 = subjects.create_subject(db, fixed_clock, a, "영어", "solo", None, cards_enabled=True)["id"]
    first = add(db, fixed_clock, sid, a, 8)
    add(db, fixed_clock, s2, a, 7)
    queue = review.today_queue(db, fixed_clock, a)
    assert len(queue) == 10
    assert [c["id"] for c in queue[:8]] == first
    counts = review.today_counts(db, fixed_clock, a)
    assert counts.total == 10 and counts.by_subject == {sid: 8, s2: 2}
    assert len(review.today_queue(db, fixed_clock, a, s2)) == counts.by_subject[s2] == 2


def test_seen_new_cards_reduce_then_reset_next_day(db, fixed_clock, world):
    sid, a, _ = world
    ids = add(db, fixed_clock, sid, a, 15)
    for cid in ids[:3]:
        assert review.save_answer(db, fixed_clock, a, cid, True, None, None)
    assert len(review.today_queue(db, fixed_clock, a)) == 7
    fixed_clock.advance(timedelta(days=1))
    queue = review.today_queue(db, fixed_clock, a)
    assert len(queue) == 13
    # the three known cards are due in 1 day: oldest due date first, then new cards
    assert [c["id"] for c in queue[:3]] == ids[:3]
    assert queue[3]["stage"] is None


def test_due_order_oldest_first(db, fixed_clock, world):
    sid, a, _ = world
    c1, c2 = add(db, fixed_clock, sid, a, 2)
    db.execute(
        "INSERT INTO card_progress (user_id, card_id, stage, due_date, last_reviewed_on)"
        " VALUES (?, ?, 1, '2026-11-01', '2026-10-01'), (?, ?, 1, '2026-10-20', '2026-10-01')",
        (a, c1, a, c2),
    )
    assert [c["id"] for c in review.today_queue(db, fixed_clock, a)] == [c2, c1]


def test_not_shown(db, fixed_clock, world, login_as):
    sid, a, b = world
    (ok,) = add(db, fixed_clock, sid, a, 1)
    add(db, fixed_clock, sid, a, 1, back="")
    assert [c["id"] for c in review.today_queue(db, fixed_clock, a)] == [ok]
    assert review.today_queue(db, fixed_clock, b) == []  # teacher
    db.execute("UPDATE subjects SET cards_enabled = 0 WHERE id = ?", (sid,))
    assert review.today_queue(db, fixed_clock, a) == []
    db.execute("UPDATE subjects SET cards_enabled = 1, archived_at = 'x' WHERE id = ?", (sid,))
    assert review.today_queue(db, fixed_clock, a) == []
    db.execute("UPDATE subjects SET archived_at = NULL WHERE id = ?", (sid,))
    db.execute("UPDATE subject_members SET left_at = 'x' WHERE user_id = ?", (a,))
    assert review.today_queue(db, fixed_clock, a) == []
    assert not review.save_answer(db, fixed_clock, a, ok, True, None, None)
    db.execute("UPDATE subject_members SET left_at = NULL WHERE user_id = ?", (a,))
    assert len(review.today_queue(db, fixed_clock, a)) == 1


def test_progress_kept_when_turned_off_and_on(db, fixed_clock, world):
    sid, a, _ = world
    (cid,) = add(db, fixed_clock, sid, a, 1)
    review.save_answer(db, fixed_clock, a, cid, True, None, None)
    db.execute("UPDATE subjects SET cards_enabled = 0 WHERE id = ?", (sid,))
    db.execute("UPDATE subjects SET cards_enabled = 1 WHERE id = ?", (sid,))
    assert progress(db, a, cid)["stage"] == 0


def test_double_press_counts_once(db, fixed_clock, world):
    sid, a, _ = world
    (cid,) = add(db, fixed_clock, sid, a, 1)
    assert review.save_answer(db, fixed_clock, a, cid, True, None, None)
    assert not review.save_answer(db, fixed_clock, a, cid, True, None, None)
    p = progress(db, a, cid)
    assert (p["stage"], p["due_date"]) == (0, "2026-11-04")
    day = db.execute("SELECT * FROM review_days").rows[0]
    assert (day["seen_count"], day["known_count"], day["new_count"]) == (1, 1, 1)

    fixed_clock.advance(timedelta(days=3))
    assert review.save_answer(db, fixed_clock, a, cid, True, 0, "2026-11-04")
    assert not review.save_answer(db, fixed_clock, a, cid, True, 0, "2026-11-04")
    assert progress(db, a, cid)["stage"] == 1
    assert sum(r["seen_count"] for r in db.execute("SELECT * FROM review_days").rows) == 2


def test_stale_form_changes_nothing(db, fixed_clock, world):
    sid, a, _ = world
    (cid,) = add(db, fixed_clock, sid, a, 1)
    review.save_answer(db, fixed_clock, a, cid, True, None, None)
    assert not review.save_answer(db, fixed_clock, a, cid, False, 3, "2026-11-01")
    assert progress(db, a, cid)["stage"] == 0


def test_progress_is_per_user(db, fixed_clock, world, login_as):
    sid, a, b = world
    login_as("다온")
    c = uid(db, "다온")
    members.add_member(db, fixed_clock, sid, c, "learner")
    (cid,) = add(db, fixed_clock, sid, a, 1)
    review.save_answer(db, fixed_clock, a, cid, True, None, None)
    assert progress(db, c, cid) is None
    assert [x["id"] for x in review.today_queue(db, fixed_clock, c)] == [cid]
    assert review.today_queue(db, fixed_clock, a) == []


def test_deleted_card_is_ignored(db, fixed_clock, world):
    sid, a, _ = world
    (cid,) = add(db, fixed_clock, sid, a, 1)
    db.execute("DELETE FROM cards WHERE id = ?", (cid,))
    assert not review.save_answer(db, fixed_clock, a, cid, True, None, None)
    assert db.execute("SELECT COUNT(*) AS n FROM card_progress").rows[0]["n"] == 0


def test_tomorrow_count_and_timezone(db, fixed_clock, world):
    sid, a, _ = world
    ids = add(db, fixed_clock, sid, a, 2)
    review.save_answer(db, fixed_clock, a, ids[0], True, None, None)
    review.save_answer(db, fixed_clock, a, ids[1], False, None, None)
    assert review.tomorrow_count(db, fixed_clock, a) == 2
    # 15:00 UTC is already the next day in Seoul (2026-11-03): due dates count from there
    assert progress(db, a, ids[0])["last_reviewed_on"] == "2026-11-03"


def test_count_queries_do_not_grow(db, fixed_clock, world):
    sid, a, _ = world
    add(db, fixed_clock, sid, a, 3)
    calls = []

    class Spy:
        def execute(self, sql, params=()):
            calls.append(sql)
            return db.execute(sql, params)

    review.today_counts(Spy(), fixed_clock, a)
    base = len(calls)
    for i in range(4):
        s = subjects.create_subject(
            db, fixed_clock, a, f"과목{i}", "solo", None, cards_enabled=True
        )
        add(db, fixed_clock, s["id"], a, 2)
    calls.clear()
    review.today_counts(Spy(), fixed_clock, a)
    assert len(calls) == base


def test_not_yet_due_card_is_not_advanced(db, fixed_clock, world):
    sid, a, _ = world
    (cid,) = add(db, fixed_clock, sid, a, 1)
    assert review.save_answer(db, fixed_clock, a, cid, True, None, None)
    row = progress(db, a, cid)
    assert not review.save_answer(db, fixed_clock, a, cid, True, row["stage"], row["due_date"])
    assert progress(db, a, cid)["stage"] == row["stage"]
