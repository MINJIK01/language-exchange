import pytest

from app.cards import service as cards
from app.subjects import members
from app.subjects import service as subjects


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    login_as("가온")
    login_as("나래")
    a, b = uid(db, "가온"), uid(db, "나래")
    s = subjects.create_subject(db, fixed_clock, a, "중국어", "learn", "learner")
    members.add_member(db, fixed_clock, s["id"], b, "helper")
    return s["id"], a, b


def test_existing_subjects_start_off(db, world):
    sid, _, _ = world
    assert not cards.cards_enabled(db, sid)
    assert subjects.get_subject(db, sid)["card_reading"] is None


def test_validation_and_strip(db, fixed_clock, world):
    sid, a, _ = world
    with pytest.raises(cards.InvalidCard):
        cards.add_card(db, fixed_clock, sid, a, "가" * 201)
    with pytest.raises(cards.InvalidCard):
        cards.add_card(db, fixed_clock, sid, a, "   ")
    with pytest.raises(cards.InvalidCard):
        cards.add_card(db, fixed_clock, sid, a, "앞", "뒤" * 1001)
    r = cards.add_card(db, fixed_clock, sid, a, "  你好  ", "  안녕  ")
    card = cards.get_card(db, sid, r.card_id)
    assert (card["front"], card["back"]) == ("你好", "안녕")
    assert cards.add_card(db, fixed_clock, sid, a, "가" * 200).created


def test_duplicate_front_returns_existing(db, fixed_clock, world):
    sid, a, b = world
    first = cards.add_card(db, fixed_clock, sid, a, "你好")
    again = cards.add_card(db, fixed_clock, sid, b, " 你好 ", "안녕")
    assert again.card_id == first.card_id and not again.created
    assert cards.card_count(db, sid) == 1
    assert cards.get_card(db, sid, first.card_id)["back"] == ""


def test_concurrent_fill_keeps_first(db, fixed_clock, world):
    sid, a, b = world
    cid = cards.add_card(db, fixed_clock, sid, a, "你好").card_id
    assert cards.fill_card(db, fixed_clock, sid, cid, b, "안녕")["filled_by"] == b
    assert cards.fill_card(db, fixed_clock, sid, cid, a, "다른 뜻") is None
    assert cards.get_card(db, sid, cid)["back"] == "안녕"
    with pytest.raises(cards.CardNotFound):
        cards.fill_card(db, fixed_clock, sid, 999, b, "x")


def test_edit_and_delete(db, fixed_clock, world):
    sid, a, _ = world
    c1 = cards.add_card(db, fixed_clock, sid, a, "一", "하나").card_id
    c2 = cards.add_card(db, fixed_clock, sid, a, "二", "둘").card_id
    assert cards.edit_card(db, sid, c1, "一", "일").created
    assert cards.get_card(db, sid, c1)["edited"] == 1
    assert cards.edit_card(db, sid, c1, "二", "x").card_id == c2
    cards.delete_card(db, sid, c2)
    assert cards.card_count(db, sid) == 1


def card(created_by, filled_by=None):
    return {"created_by": created_by, "filled_by": filled_by}


def test_permission_table():
    me, other = 1, 2
    # learn: learner
    assert cards.can_add("learn", "learner")
    assert not cards.can_fill("learn", "learner", me, card(me))
    assert cards.can_edit("learn", "learner", me, card(me))
    assert cards.can_delete("learn", "learner", me, card(me, other))
    assert not cards.can_edit("learn", "learner", me, card(other))
    # learn: teacher
    assert cards.can_add("learn", "helper")
    assert cards.can_fill("learn", "helper", me, card(other))
    assert cards.can_edit("learn", "helper", me, card(other))
    assert cards.can_delete("learn", "helper", me, card(other))
    # solo
    assert cards.can_add("solo", "learner") and not cards.can_add("solo", "helper")
    assert cards.can_fill("solo", "learner", me, card(me))
    assert cards.can_edit("solo", "learner", me, card(me))
    assert not cards.can_fill("solo", "helper", me, card(other))
    assert not cards.can_edit("solo", "helper", me, card(other))
    assert not cards.can_delete("solo", "helper", me, card(other))


def test_together_only_creator_and_filler_edit():
    me, a, b = 1, 2, 3
    assert cards.can_add("together", "learner")
    assert cards.can_fill("together", "learner", me, card(a))
    assert not cards.can_fill("together", "learner", me, card(me))
    assert cards.can_edit("together", "learner", me, card(me))
    assert cards.can_edit("together", "learner", me, card(a, me))
    assert not cards.can_edit("together", "learner", me, card(a, b))
    assert not cards.can_delete("together", "learner", me, card(a, b))


def test_lists_split_and_page(db, fixed_clock, world):
    sid, a, b = world
    cards.add_card(db, fixed_clock, sid, a, "빈것")
    cards.add_card(db, fixed_clock, sid, b, "선생빈것")
    for i in range(55):
        cards.add_card(db, fixed_clock, sid, a, f"카드{i}", "뜻")
    mine = cards.list_cards(db, sid, a, "learn", "learner")
    assert [c["front"] for c in mine.waiting] == ["빈것", "선생빈것"][:1]
    assert mine.to_explain == []
    assert len(mine.cards) == 50 and mine.has_more
    assert mine.cards[0]["front"] == "카드54"
    teacher = cards.list_cards(db, sid, b, "learn", "helper", page=2)
    assert [c["front"] for c in teacher.to_explain] == ["빈것", "선생빈것"]
    assert len(teacher.cards) == 5 and not teacher.has_more


def test_list_query_count_is_fixed(db, fixed_clock, world):
    sid, a, _ = world
    for i in range(10):
        cards.add_card(db, fixed_clock, sid, a, f"c{i}", "x" if i % 2 else "")
    calls = []

    class Spy:
        def execute(self, sql, params=()):
            calls.append(sql)
            return db.execute(sql, params)

    cards.list_cards(Spy(), sid, a, "learn", "learner")
    assert len(calls) == 2
