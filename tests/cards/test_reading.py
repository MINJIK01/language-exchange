import pytest

from app.cards import service as cards
from app.cards.reading import _HAN_RUN, make_reading, pinyin, romanize
from app.subjects import service as subjects


@pytest.mark.parametrize(
    ("hangul", "roman"),
    [
        ("같이", "gachi"),
        ("좋다", "jota"),
        ("신라", "silla"),
        ("독립문", "dongnimmun"),
        ("압구정", "apgujeong"),
        ("굳이", "guji"),
        ("싫어", "sireo"),
        ("잃어버리다", "ireobeorida"),
        ("끓이다", "kkeurida"),
        ("좋네", "jonne"),
        ("낳는", "nanneun"),
        ("닫히다", "dachida"),
        ("잡혀", "japyeo"),
        ("밖에", "bakke"),
        ("칼날", "kallal"),
        ("국물", "gungmul"),
        ("옷", "ot"),
        ("한글 공부", "hangeul gongbu"),
    ],
)
def test_romanize(hangul, roman):
    assert romanize(hangul) == roman


def test_romanize_without_hangul_is_empty():
    assert romanize("慢慢来 abc 123") == ""
    assert romanize("") == ""


def test_pinyin():
    assert pinyin("慢慢来") == "màn màn lái"
    assert pinyin("hello") == ""
    assert pinyin("한글") == ""
    assert pinyin("hello 你好 abc") == "nǐ hǎo"


def test_make_reading_by_setting():
    assert make_reading("pinyin", "慢慢来") == "màn màn lái"
    assert make_reading("romaja", "같이") == "gachi"
    assert make_reading("pinyin", "같이") == ""
    assert make_reading(None, "慢慢来") == ""


@pytest.fixture
def world(login_as, db, fixed_clock):
    client = login_as("가온")
    a = db.execute("SELECT id FROM users WHERE name = '가온'").rows[0]["id"]
    s = subjects.create_subject(db, fixed_clock, a, "중국어", "solo", "learner", cards_enabled=True)
    return s["id"], a, client


def edit(db, clock, sid, cid, uid, front, reading):
    return cards.edit_card(db, clock, sid, cid, uid, "solo", "learner", front, reading, "")


def test_no_setting_makes_no_reading(db, fixed_clock, world):
    sid, a, _ = world
    cid = cards.add_card(db, fixed_clock, sid, a, "慢慢来").card_id
    assert cards.get_card(db, sid, cid)["reading"] == ""


def test_saved_reading_kept_when_edited_until_front_changes(db, fixed_clock, world):
    sid, a, _ = world
    subjects.set_cards(db, sid, True, "pinyin")
    cid = cards.add_card(db, fixed_clock, sid, a, "很长").card_id
    assert cards.get_card(db, sid, cid)["reading"] == "hěn zhǎng"
    edit(db, fixed_clock, sid, cid, a, "很长", "hěn cháng")
    card = cards.get_card(db, sid, cid)
    assert (card["reading"], card["reading_edited"]) == ("hěn cháng", 1)
    subjects.set_cards(db, sid, True, "pinyin")
    assert cards.get_card(db, sid, cid)["reading"] == "hěn cháng"
    edit(db, fixed_clock, sid, cid, a, "慢慢来", "hěn cháng")
    card = cards.get_card(db, sid, cid)
    assert (card["reading"], card["reading_edited"]) == ("màn màn lái", 0)


def test_changing_the_setting_remakes_only_unedited(db, fixed_clock, world):
    sid, a, _ = world
    subjects.set_cards(db, sid, True, "pinyin")
    plain = cards.add_card(db, fixed_clock, sid, a, "你好").card_id
    mine = cards.add_card(db, fixed_clock, sid, a, "很长").card_id
    edit(db, fixed_clock, sid, mine, a, "很长", "hěn cháng")
    subjects.set_cards(db, sid, True, "romaja")
    assert cards.get_card(db, sid, plain)["reading"] == ""
    assert cards.get_card(db, sid, mine)["reading"] == "hěn cháng"
    subjects.set_cards(db, sid, True, "pinyin")
    assert cards.get_card(db, sid, plain)["reading"] == "nǐ hǎo"


def test_setting_none_hides_but_keeps_edited(db, fixed_clock, world):
    sid, a, client = world
    subjects.set_cards(db, sid, True, "pinyin")
    cid = cards.add_card(db, fixed_clock, sid, a, "很长").card_id
    edit(db, fixed_clock, sid, cid, a, "很长", "hěn cháng")
    other = cards.add_card(db, fixed_clock, sid, a, "你好", "안녕").card_id
    assert "hěn cháng" in client.get(f"/subjects/{sid}?tab=cards").text
    assert "nǐ hǎo" in client.get(f"/subjects/{sid}/cards/{other}").text
    subjects.set_cards(db, sid, True, None)
    assert cards.get_card(db, sid, cid)["reading"] == "hěn cháng"
    assert "hěn cháng" not in client.get(f"/subjects/{sid}?tab=cards").text
    assert "nǐ hǎo" not in client.get(f"/subjects/{sid}/cards/{other}").text
    assert "hěn cháng" in client.get(f"/subjects/{sid}/cards/{cid}/edit").text
    # saving the edit form untouched keeps the edited reading
    edit(db, fixed_clock, sid, cid, a, "很长", "hěn cháng")
    assert cards.get_card(db, sid, cid)["reading_edited"] == 1
    assert cards.card_count(db, sid) == 2


def test_hiding_the_automatic_one_does_not_count_as_an_edit(db, fixed_clock, world):
    sid, a, _ = world
    subjects.set_cards(db, sid, True, "pinyin")
    cid = cards.add_card(db, fixed_clock, sid, a, "你好").card_id
    subjects.set_cards(db, sid, True, None)
    edit(db, fixed_clock, sid, cid, a, "你好", "")
    assert cards.get_card(db, sid, cid)["reading_edited"] == 0


def test_pinyin_covers_extension_b_and_compatibility_han():
    assert pinyin("\U00020000") != ""
    assert _HAN_RUN.findall("\uf900")


def test_pinyin_leaves_out_han_the_library_does_not_know():
    assert "𠮷" not in pinyin("𠮷")


def test_long_automatic_reading_fits_the_edit_limit():
    assert len(make_reading("pinyin", "中" * 50)) <= cards.READING_MAX_LENGTH
    assert len(make_reading("romaja", "가" * 100)) <= cards.READING_MAX_LENGTH
