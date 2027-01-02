from datetime import date

import pytest

from app.auth.service import create_user
from app.cards.service import CardNotFound
from app.subjects.service import SubjectArchived, archive_subject, create_subject
from app.tasks.card_homework import CardsNotEnabled, InvalidCardHomework, create_card_homework
from app.tasks.manage import delete_task

DUE = date(2026, 11, 3)


def _card(db, subject, front, reading=""):
    return int(
        db.execute(
            "INSERT INTO cards (subject_id, front, reading, created_by, created_at)"
            " VALUES (?, ?, ?, 1, 'x') RETURNING id",
            (subject, front, reading),
        ).rows[0]["id"]
    )


def _count(db, table):
    return db.execute(f"SELECT COUNT(*) AS n FROM {table}").rows[0]["n"]


@pytest.fixture
def setup(db, fixed_clock):
    owner = int(create_user(db, fixed_clock, "가온", "password1")["id"])
    subject = int(create_subject(db, fixed_clock, owner, "영어", "learn", "helper")["id"])
    db.execute("UPDATE subjects SET cards_enabled = 1 WHERE id = ?", (subject,))
    return owner, subject


def _make(db, clock, owner, subject, ids, kind="sentence", **kw):
    return create_card_homework(db, clock, subject, owner, kind, ids, DUE, **kw)


@pytest.mark.parametrize("count", [0, 21])
def test_count_out_of_range(db, fixed_clock, setup, count):
    owner, subject = setup
    ids = [_card(db, subject, f"c{i}") for i in range(count)]
    with pytest.raises(InvalidCardHomework):
        _make(db, fixed_clock, owner, subject, ids)
    assert _count(db, "tasks") == 0


def test_duplicate_and_foreign_and_missing(db, fixed_clock, setup):
    owner, subject = setup
    other = int(create_subject(db, fixed_clock, owner, "중국어", "learn", "helper")["id"])
    a = _card(db, subject, "a")
    foreign = _card(db, other, "b")
    with pytest.raises(InvalidCardHomework):
        _make(db, fixed_clock, owner, subject, [a, a])
    with pytest.raises(CardNotFound):
        _make(db, fixed_clock, owner, subject, [a, foreign])
    db.execute("DELETE FROM cards WHERE id = ?", (a,))
    with pytest.raises(CardNotFound):
        _make(db, fixed_clock, owner, subject, [a])
    assert _count(db, "tasks") == 0
    assert _count(db, "task_cards") == 0


def test_twenty_cards_keep_snapshot(db, fixed_clock, setup):
    owner, subject = setup
    ids = [_card(db, subject, f"c{i}", f"r{i}") for i in range(20)]
    task = _make(db, fixed_clock, owner, subject, ids, title="숙제")
    assert task["homework_kind"] == "sentence"
    rows = db.execute(
        "SELECT card_id, front, reading, position FROM task_cards ORDER BY position"
    ).rows
    assert [r["card_id"] for r in rows] == ids
    assert rows[3]["front"] == "c3" and rows[3]["reading"] == "r3" and rows[3]["position"] == 4


def test_auto_title_in_creator_language(db, fixed_clock, setup):
    owner, subject = setup
    ids = [_card(db, subject, f"c{i}") for i in range(4)]
    assert _make(db, fixed_clock, owner, subject, ids[:3], title=" ")["title"] == (
        "카드 3장으로 문장 쓰기"
    )
    assert _make(db, fixed_clock, owner, subject, ids, "meaning")["title"] == "카드 4장 뜻 적기"
    db.execute("UPDATE users SET lang = 'en' WHERE id = ?", (owner,))
    assert "3" in _make(db, fixed_clock, owner, subject, ids[:3])["title"]


def test_disabled_and_archived(db, fixed_clock, setup):
    owner, subject = setup
    a = _card(db, subject, "a")
    archive_subject(db, fixed_clock, subject)
    with pytest.raises(SubjectArchived):
        _make(db, fixed_clock, owner, subject, [a])
    db.execute("UPDATE subjects SET archived_at = NULL, cards_enabled = 0")
    with pytest.raises(CardsNotEnabled):
        _make(db, fixed_clock, owner, subject, [a])
    assert _count(db, "tasks") == 0


def test_delete_task_removes_card_rows(db, fixed_clock, setup):
    owner, subject = setup
    ids = [_card(db, subject, "a"), _card(db, subject, "b")]
    task = _make(db, fixed_clock, owner, subject, ids)
    delete_task(db, owner, subject, int(task["id"]))
    assert _count(db, "task_cards") == 0
    assert _count(db, "task_card_answers") == 0


def test_card_deleted_during_save_undoes_everything(db, fixed_clock, setup):
    owner, subject = setup
    ids = [_card(db, subject, "a"), _card(db, subject, "b")]

    class Racing:
        def execute(self, sql, params=()):
            return db.execute(sql, params)

        def batch(self, statements):
            db.execute("DELETE FROM cards WHERE id = ?", (ids[1],))
            return db.batch(statements)

    with pytest.raises(CardNotFound):
        _make(Racing(), fixed_clock, owner, subject, ids)
    assert _count(db, "tasks") == 0
    assert _count(db, "task_cards") == 0
