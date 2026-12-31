from datetime import UTC, datetime, timedelta

import pytest

from app.cards import service as cards
from app.core.clock import FixedClock
from app.push import jobs, notify
from tests.push.test_notify import NOON_UTC, Recorder, World, noon, sender, tr  # noqa: F401

NIGHT_UTC = datetime(2026, 11, 2, 14, 0, tzinfo=UTC)  # 23:00 in Seoul
MORNING_UTC = datetime(2026, 11, 2, 23, 30, tzinfo=UTC)  # 08:30 next day in Seoul


def make(db, clock, kind="learn", roles=None):
    """A card subject; roles maps a name to its role. The first name creates the subject."""
    w = World(db, clock)
    roles = roles or {"가온": "helper", "나래": "learner", "다온": "learner"}
    ids = {name: w.user(name) for name in roles}
    s = w.subject(ids["가온"], kind=kind, name="중국어 단어")
    db.execute("UPDATE subjects SET cards_enabled = 1 WHERE id = ?", (s,))
    for name, role in roles.items():
        w.member(s, ids[name], role)
    return w, s, ids


def ask(w, s, user, front="舍不得"):
    return cards.add_card(w.db, w.clock, s, user, front).card_id


@pytest.mark.parametrize(
    ("kind", "roles", "asker", "expected"),
    [
        ("learn", {"가온": "helper", "나래": "learner", "다온": "learner"}, "나래", ["가온"]),
        ("solo", {"가온": "helper", "나래": "learner", "다온": "learner"}, "나래", ["가온"]),
        ("learn", {"가온": "helper", "하람": "helper", "나래": "learner"}, "가온", ["하람"]),
        (
            "learn",
            {"가온": "learner", "나래": "learner", "다온": "learner"},
            "나래",
            ["가온", "다온"],
        ),
        (
            "together",
            {"가온": "learner", "나래": "learner", "다온": "learner"},
            "나래",
            ["가온", "다온"],
        ),
        (
            "together",
            {"가온": "helper", "나래": "learner", "다온": "learner"},
            "나래",
            ["가온", "다온"],
        ),
    ],
)
def test_ask_recipients_by_kind_and_overseer(db, noon, kind, roles, asker, expected):  # noqa: F811
    w, s, ids = make(db, noon, kind, roles)
    card = ask(w, s, ids[asker])
    got = notify.recipients_card_asked(db, card, ids[asker])
    assert got == sorted(ids[n] for n in expected)


def test_ask_text_link_and_no_back(db, noon, tr, sender):  # noqa: F811
    w, s, ids = make(db, noon)
    card = ask(w, s, ids["나래"])
    db.execute("UPDATE cards SET example = '비밀 예문', memo = '비밀 메모' WHERE id = ?", (card,))
    assert notify.notify_card_asked(db, noon, tr, sender, card, ids["나래"]) == 1
    (endpoint, payload) = sender.calls[0]
    assert endpoint.endswith("/가온")
    assert payload["title"] == "나래님이 설명을 부탁했어요"
    assert payload["body"] == "중국어 단어 · 舍不得"
    assert payload["url"] == f"/subjects/{s}/cards/{card}"
    assert "비밀" not in str(payload)


def test_explained_goes_to_the_asker_in_their_language(db, noon, tr, sender):  # noqa: F811
    w, s, ids = make(db, noon)
    db.execute("UPDATE users SET lang = 'en' WHERE id = ?", (ids["나래"],))
    card = ask(w, s, ids["나래"])
    cards.fill_card(db, noon, s, card, ids["가온"], "아쉽다", "비밀 예문", "비밀 메모")
    assert notify.notify_card_explained(db, noon, tr, sender, card, ids["가온"]) == 1
    payload = sender.calls[0][1]
    assert payload["title"] == "가온 left an explanation"
    assert payload["body"] == "중국어 단어 · 舍不得"
    assert "아쉽다" not in str(payload) and "비밀" not in str(payload)
    assert payload["url"] == f"/subjects/{s}/cards/{card}"
    # Filling your own card tells no one.
    assert notify.recipients_card_explained(db, card, ids["나래"]) == []


def test_zh_title(db, noon, tr, sender):  # noqa: F811
    w, s, ids = make(db, noon)
    db.execute("UPDATE users SET lang = 'zh' WHERE id = ?", (ids["가온"],))
    card = ask(w, s, ids["나래"])
    notify.notify_card_asked(db, noon, tr, sender, card, ids["나래"])
    assert sender.calls[0][1]["title"] == "나래请你解释一下"


def test_one_ask_per_hour_and_explained_counted_apart(db, noon, tr, sender):  # noqa: F811
    w, s, ids = make(db, noon)
    first, second = ask(w, s, ids["나래"], "a"), ask(w, s, ids["나래"], "b")
    assert notify.notify_card_asked(db, noon, tr, sender, first, ids["나래"]) == 1
    assert notify.notify_card_asked(db, noon, tr, sender, second, ids["나래"]) == 0
    late = FixedClock(NOON_UTC + timedelta(minutes=59))
    assert notify.notify_card_asked(db, late, tr, sender, second, ids["나래"]) == 0
    # Explanations are a kind of their own: filling the asker's card still gets through.
    cards.fill_card(db, noon, s, first, ids["가온"], "뜻")
    assert notify.notify_card_explained(db, noon, tr, sender, first, ids["가온"]) == 1
    later = FixedClock(NOON_UTC + timedelta(hours=1))
    assert notify.notify_card_asked(db, later, tr, sender, second, ids["나래"]) == 1
    assert len(sender.calls) == 3


def test_hour_is_kept_per_subject(db, noon, tr, sender):  # noqa: F811
    w, s, ids = make(db, noon)
    other = w.subject(ids["가온"], name="영어")
    db.execute("UPDATE subjects SET cards_enabled = 1 WHERE id = ?", (other,))
    w.member(other, ids["가온"], "helper")
    w.member(other, ids["나래"], "learner")
    one, two = ask(w, s, ids["나래"]), ask(w, other, ids["나래"])
    assert notify.notify_card_asked(db, noon, tr, sender, one, ids["나래"]) == 1
    assert notify.notify_card_asked(db, noon, tr, sender, two, ids["나래"]) == 1


def test_switch_off_and_cards_off_send_nothing(db, noon, tr, sender):  # noqa: F811
    w, s, ids = make(db, noon)
    card = ask(w, s, ids["나래"])
    w.pref_off(ids["가온"], "card")
    assert notify.notify_card_asked(db, noon, tr, sender, card, ids["나래"]) == 0
    w.pref_off(ids["나래"], "card")
    cards.fill_card(db, noon, s, card, ids["가온"], "뜻")
    assert notify.notify_card_explained(db, noon, tr, sender, card, ids["가온"]) == 0
    w.db.execute("DELETE FROM push_prefs")
    db.execute("UPDATE subjects SET cards_enabled = 0 WHERE id = ?", (s,))
    assert notify.notify_card_explained(db, noon, tr, sender, card, ids["가온"]) == 0
    assert sender.calls == []


def test_night_is_held_and_sent_in_the_morning(db, tr, sender):  # noqa: F811
    night = FixedClock(NIGHT_UTC)
    w, s, ids = make(db, night)
    card = ask(w, s, ids["나래"])
    assert notify.notify_card_asked(db, night, tr, sender, card, ids["나래"]) == 1
    assert sender.calls == []
    held = db.execute("SELECT * FROM push_pending").rows
    assert [(r["kind"], r["card_id"], r["user_id"]) for r in held] == [
        ("card_ask", card, ids["가온"])
    ]
    morning = FixedClock(MORNING_UTC)
    assert jobs.run(db, morning, tr, sender) == 1
    assert sender.calls[0][1]["url"] == f"/subjects/{s}/cards/{card}"
    assert db.execute("SELECT * FROM push_pending").rows == []


@pytest.mark.parametrize("change", ["delete", "filled", "off"])
def test_morning_drops_what_is_moot(db, tr, sender, change):  # noqa: F811
    night = FixedClock(NIGHT_UTC)
    w, s, ids = make(db, night)
    card = ask(w, s, ids["나래"])
    notify.notify_card_asked(db, night, tr, sender, card, ids["나래"])
    if change == "delete":
        db.execute("DELETE FROM cards WHERE id = ?", (card,))
    elif change == "filled":
        cards.fill_card(db, night, s, card, ids["다온"], "뜻")
    else:
        db.execute("UPDATE subjects SET cards_enabled = 0 WHERE id = ?", (s,))
    assert jobs.run(db, FixedClock(MORNING_UTC), tr, sender) == 0
    assert sender.calls == []
    assert db.execute("SELECT * FROM push_pending").rows == []


def test_morning_keeps_an_explained_card_that_is_filled(db, tr, sender):  # noqa: F811
    night = FixedClock(NIGHT_UTC)
    w, s, ids = make(db, night)
    card = ask(w, s, ids["나래"])
    cards.fill_card(db, night, s, card, ids["가온"], "뜻")
    notify.notify_card_explained(db, night, tr, sender, card, ids["가온"])
    assert jobs.run(db, FixedClock(MORNING_UTC), tr, sender) == 1
    assert sender.calls[0][1]["title"] == "가온님이 설명을 남겼어요"
