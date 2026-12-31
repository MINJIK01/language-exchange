import pytest

from app.cards import service as cards
from app.core.db import DatabaseError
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


def edit(db, clock, sid, cid, uid_, kind, role, **kw):
    f = {"front": "一", "reading": "", "back": "하나", **kw}
    return cards.edit_card(db, clock, sid, cid, uid_, kind, role, **f)


def test_edit_front_side_only_for_creator_or_overseer(db, fixed_clock, world):
    sid, a, b = world
    cid = cards.add_card(db, fixed_clock, sid, a, "一", reading="yi").card_id
    cards.fill_card(db, fixed_clock, sid, cid, b, "하나")
    assert edit(
        db, fixed_clock, sid, cid, a, "learn", "learner", front="壹", reading="yi", back="x"
    ).created
    card = cards.get_card(db, sid, cid)
    assert (card["front"], card["back"]) == ("壹", "하나")  # learner did not fill: back kept
    assert card["reading_edited"] == 0
    edit(db, fixed_clock, sid, cid, b, "learn", "helper", front="壹", reading="yī", back="하나")
    assert cards.get_card(db, sid, cid)["reading_edited"] == 1


def test_edit_back_side_only_for_filler_or_overseer(db, fixed_clock, world):
    sid, a, b = world
    cid = cards.add_card(db, fixed_clock, sid, b, "一", "하나").card_id
    with pytest.raises(cards.NotAllowed):
        edit(db, fixed_clock, sid, cid, a, "learn", "learner", front="x", back="변경")
    edit(db, fixed_clock, sid, cid, b, "learn", "learner", front="一", back="변경")
    card = cards.get_card(db, sid, cid)
    assert (card["front"], card["back"]) == ("一", "변경")


def test_filled_back_cannot_be_emptied(db, fixed_clock, world):
    sid, a, b = world
    cid = cards.add_card(db, fixed_clock, sid, a, "一", "하나").card_id
    with pytest.raises(cards.InvalidCard):
        edit(db, fixed_clock, sid, cid, a, "learn", "learner", back=" ")
    card = cards.get_card(db, sid, cid)
    assert (card["back"], card["filled_by"]) == ("하나", a)
    edit(db, fixed_clock, sid, cid, b, "learn", "helper", back="다시")
    assert cards.get_card(db, sid, cid)["filled_by"] == a


def test_edit_front_race_on_unique_returns_the_other_card(db, fixed_clock, world):
    sid, a, _ = world
    c1 = cards.add_card(db, fixed_clock, sid, a, "一", "하나").card_id

    class Racing:
        def execute(self, sql, params=()):
            if sql.startswith("UPDATE"):
                cards.add_card(db, fixed_clock, sid, a, "二", "둘")
                raise DatabaseError("UNIQUE constraint failed: cards.subject_id, cards.front")
            return db.execute(sql, params)

    res = cards.edit_card(Racing(), fixed_clock, sid, c1, a, "learn", "learner", "二", "", "하나")
    assert not res.created and res.card_id != c1
    assert cards.get_card(db, sid, c1)["front"] == "一"


def test_edit_front_taken_and_delete(db, fixed_clock, world):
    sid, a, _ = world
    c1 = cards.add_card(db, fixed_clock, sid, a, "一", "하나").card_id
    c2 = cards.add_card(db, fixed_clock, sid, a, "二", "둘").card_id
    res = edit(db, fixed_clock, sid, c1, a, "learn", "learner", front="二")
    assert res.card_id == c2 and not res.created
    assert cards.get_card(db, sid, c1)["front"] == "一"
    cards.delete_card(db, sid, c2)
    assert cards.card_count(db, sid) == 1


def test_front_is_one_line_and_reading_limited(db, fixed_clock, world):
    sid, a, _ = world
    with pytest.raises(cards.InvalidCard):
        cards.add_card(db, fixed_clock, sid, a, "가\n나")
    with pytest.raises(cards.InvalidCard):
        cards.add_card(db, fixed_clock, sid, a, "가", reading="x" * 201)


def test_fill_keeps_reading(db, fixed_clock, world):
    sid, a, b = world
    cid = cards.add_card(db, fixed_clock, sid, a, "你好", reading="nǐ hǎo").card_id
    cards.fill_card(db, fixed_clock, sid, cid, b, "안녕")
    assert cards.get_card(db, sid, cid)["reading"] == "nǐ hǎo"


def card(created_by, filled_by=None):
    return {"created_by": created_by, "filled_by": filled_by}


def test_permission_table():
    me, other = 1, 2
    for kind, role in (("learn", "learner"), ("solo", "learner"), ("together", "learner")):
        assert cards.can_edit_front(kind, role, me, card(me))
        assert not cards.can_edit_front(kind, role, me, card(other))
        assert cards.can_edit_back(kind, role, me, card(other, me))
        assert not cards.can_edit_back(kind, role, me, card(me, other))
    for kind in ("learn", "solo"):
        assert cards.can_edit_front(kind, "helper", me, card(other))
        assert cards.can_edit_back(kind, "helper", me, card(other, other))
    assert not cards.can_edit_front("together", "helper", me, card(other))
    assert not cards.can_edit_back("together", "helper", me, card(other, other))
    assert cards.can_delete(me, card(me), other)
    assert cards.can_delete(me, card(other), me)
    assert not cards.can_delete(me, card(other), other)


def test_lists_split_and_page(db, fixed_clock, world):
    sid, a, b = world
    cards.add_card(db, fixed_clock, sid, a, "빈것")
    cards.add_card(db, fixed_clock, sid, b, "선생빈것")
    for i in range(55):
        cards.add_card(db, fixed_clock, sid, a, f"카드{i}", "뜻")
    mine = cards.list_cards(db, sid, a)
    assert [c["front"] for c in mine.waiting] == ["빈것"]
    assert [c["front"] for c in mine.to_explain] == ["선생빈것"]
    assert len(mine.cards) == 50 and mine.has_more
    assert mine.cards[0]["front"] == "카드54"
    teacher = cards.list_cards(db, sid, b, page=2)
    assert [c["front"] for c in teacher.to_explain] == ["빈것"]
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

    cards.list_cards(Spy(), sid, a)
    assert len(calls) == 2
