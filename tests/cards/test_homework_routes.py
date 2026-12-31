import re

import pytest

from app.cards import service as cards
from app.subjects import service
from tests.cards.test_routes import setup


def _ids(db, sid):
    return [r["id"] for r in db.execute("SELECT id FROM cards WHERE subject_id = ?", (sid,)).rows]


def _add(db, clock, sid, uid, n, back="뜻"):
    for i in range(n):
        cards.add_card(db, clock, sid, uid, f"c{i}", back)
    return _ids(db, sid)


def _count(db, table="tasks"):
    return db.execute(f"SELECT COUNT(*) AS n FROM {table}").rows[0]["n"]


def test_link_only_with_cards_enabled_and_active(login_as, db, fixed_clock):
    owner, other, sid, o, _ = setup(login_as, db, fixed_clock)
    assert "cards/homework" not in owner.get(f"/subjects/{sid}?tab=cards").text
    _add(db, fixed_clock, sid, o, 2)
    for client in (owner, other):
        text = client.get(f"/subjects/{sid}?tab=cards").text
        assert text.count("cards/homework") == 1 and "숙제로 내기" in text
    service.archive_subject(db, fixed_clock, sid)
    assert "cards/homework" not in owner.get(f"/subjects/{sid}?tab=cards").text


def test_link_beside_empty_group_when_only_unfilled(login_as, db, fixed_clock):
    owner, _, sid, o, n = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, n, "a")
    cards.add_card(db, fixed_clock, sid, o, "b")
    text = owner.get(f"/subjects/{sid}?tab=cards").text
    assert text.count("cards/homework") == 1
    assert text.index("cards/homework") < text.index("설명 기다리는 것") + 200
    assert text.index("설명해 줄 것") < text.index("cards/homework")


def test_off_subject_has_no_screen(login_as, db, fixed_clock):
    owner, _, sid, *_ = setup(login_as, db, fixed_clock, enabled=False)
    assert owner.get(f"/subjects/{sid}/cards/homework").status_code == 404
    assert owner.post(f"/subjects/{sid}/cards/homework", data={}).status_code == 404


def test_screen_shows_cards_newest_first(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    cards.add_card(db, fixed_clock, sid, o, "old", "뜻 하나")
    cards.add_card(db, fixed_clock, sid, o, "new")
    text = owner.get(f"/subjects/{sid}/cards/homework").text
    assert text.index(">new<") < text.index(">old<")
    assert "뜻 없음" in text and "카드로 숙제 내기" in text
    assert text.count('name="kind"') == 2
    assert re.search(r'value="sentence" checked', text)


def test_pick_buttons_follow_kind(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    _add(db, fixed_clock, sid, o, 1)
    text = owner.get(f"/subjects/{sid}/cards/homework").text
    assert re.search(r'class="pick-link kind-sentence"[^>]*data-pick="recent"', text)
    assert re.search(r'class="pick-link kind-meaning"[^>]*data-pick="empty"', text)
    css = owner.get("/static/style.css").text
    assert '[value="meaning"]:checked) .pick-link.kind-sentence' in css
    assert '[value="sentence"]:checked) .pick-link.kind-meaning' in css


@pytest.mark.parametrize(
    ("lang", "words"),
    [("ko", ["뜻 적기", "문장 쓰기"]), ("zh", ["写释义", "造句"]), ("en", ["Write meanings"])],
)
def test_three_languages(login_as, db, fixed_clock, lang, words):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    _add(db, fixed_clock, sid, o, 1)
    db.execute("UPDATE users SET lang = ? WHERE id = ?", (lang, o))
    text = owner.get(f"/subjects/{sid}/cards/homework").text
    assert all(w in text for w in words)
    assert text.count('class="hint kind-hint') == 2


def test_two_hundred_cards_shown(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    _add(db, fixed_clock, sid, o, 205)
    text = owner.get(f"/subjects/{sid}/cards/homework").text
    assert text.count('name="card_ids"') == 200


def test_post_creates_task_and_redirects(login_as, db, fixed_clock):
    owner, other, sid, o, n = setup(login_as, db, fixed_clock)
    ids = _add(db, fixed_clock, sid, o, 3)
    data = {"kind": "meaning", "card_ids": ids, "due_date": "2026-11-03", "title": ""}
    r = owner.post(f"/subjects/{sid}/cards/homework", data=data, follow_redirects=False)
    assert r.status_code == 303
    row = db.execute("SELECT * FROM tasks").rows[0]
    assert r.headers["location"] == f"/subjects/{sid}/tasks/{row['id']}?saved=created"
    assert row["homework_kind"] == "meaning" and row["title"] == "카드 3장 뜻 적기"
    assert _count(db, "task_cards") == 3


@pytest.mark.parametrize("count", [0, 21])
def test_bad_count_is_not_saved(login_as, db, fixed_clock, count):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    ids = _add(db, fixed_clock, sid, o, 21)[:count]
    data = {"kind": "sentence", "card_ids": ids, "due_date": "2026-11-03"}
    r = owner.post(f"/subjects/{sid}/cards/homework", data=data)
    assert r.status_code == 400 and "1장부터 20장까지" in r.text
    assert _count(db) == 0


def test_other_subject_card_is_not_saved(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    s2 = service.create_subject(db, fixed_clock, o, "영어", "learn", "helper", cards_enabled=True)
    cards.add_card(db, fixed_clock, s2["id"], o, "x", "y")
    foreign = _ids(db, s2["id"])
    mine = _add(db, fixed_clock, sid, o, 1)
    data = {"kind": "sentence", "card_ids": mine + foreign, "due_date": "2026-11-03"}
    r = owner.post(f"/subjects/{sid}/cards/homework", data=data)
    assert r.status_code == 400 and "그사이 지워진 카드가 있어요. 다시 골라 주세요." in r.text
    assert f'value="{mine[0]}" checked' in r.text
    assert _count(db) == 0


def test_bad_values(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    ids = _add(db, fixed_clock, sid, o, 1)
    url = f"/subjects/{sid}/cards/homework"
    assert owner.post(url, data={"kind": "x", "card_ids": ids}).status_code == 404
    assert owner.post(url, data={"card_ids": ["abc"]}).status_code == 404
    r = owner.post(url, data={"card_ids": ids, "due_date": "", "title": "t"})
    assert (
        r.status_code == 400
        and 'value="t"' in r.text
        and '<details class="fold field" open' in r.text
    )
    assert _count(db) == 0


def test_outsider_and_archived(login_as, db, fixed_clock):
    owner, _, sid, o, _ = setup(login_as, db, fixed_clock)
    stranger = login_as("다온")
    url = f"/subjects/{sid}/cards/homework"
    assert stranger.get(url).status_code == 404
    assert stranger.post(url, data={}).status_code == 404
    service.archive_subject(db, fixed_clock, sid)
    assert owner.get(url).status_code == 409
    assert owner.post(url, data={}).status_code == 409
