from app.cards import service as cards
from app.subjects import members, service


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def setup(login_as, db, clock):
    owner = login_as("가온")
    other = login_as("나래")
    o, n = uid(db, "가온"), uid(db, "나래")
    s = service.create_subject(db, clock, o, "중국어", "learn", "helper")
    members.add_member(db, clock, s["id"], n, "learner")
    return owner, other, s["id"], o


def test_create_with_cards_checkbox(login_as, db):
    owner = login_as("가온")
    assert owner.post("/subjects/new", data={"name": "A", "kind": "solo"}).status_code == 200
    owner.post("/subjects/new", data={"name": "B", "kind": "solo", "cards": "1"})
    rows = db.execute("SELECT name, cards_enabled FROM subjects ORDER BY id").rows
    assert [(r["name"], r["cards_enabled"]) for r in rows] == [("A", 0), ("B", 1)]


def test_only_creator_saves_settings(login_as, db, fixed_clock):
    owner, other, sid, _ = setup(login_as, db, fixed_clock)
    data = {"enabled": "1", "reading": "pinyin"}
    assert other.post(f"/subjects/{sid}/cards/settings", data=data).status_code == 404
    assert not cards.cards_enabled(db, sid)
    r = owner.post(f"/subjects/{sid}/cards/settings", data=data)
    assert r.status_code == 200
    row = service.get_subject(db, sid)
    assert (row["cards_enabled"], row["card_reading"]) == (1, "pinyin")
    bad = owner.post(f"/subjects/{sid}/cards/settings", data={"enabled": "1", "reading": "x"})
    assert bad.status_code == 400


def test_manage_shows_count_and_off_keeps_cards(login_as, db, fixed_clock):
    owner, _, sid, o = setup(login_as, db, fixed_clock)
    for i in range(7):
        cards.add_card(db, fixed_clock, sid, o, f"c{i}", "뜻")
    owner.post(f"/subjects/{sid}/cards/settings", data={"enabled": "1"})
    assert "꺼도 카드 7장은 지워지지 않아요." in owner.get(f"/subjects/{sid}/manage").text
    owner.post(f"/subjects/{sid}/cards/settings", data={"reading": ""})
    assert not cards.cards_enabled(db, sid)
    assert cards.card_count(db, sid) == 7
