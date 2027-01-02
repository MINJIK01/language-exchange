import pytest

from app.core.db import DatabaseError
from tests.core.test_goals_migration import NOW, seed


def add_card(db, uid, sid):
    return db.execute(
        "INSERT INTO cards (subject_id, front, created_by, created_at) "
        "VALUES (?, '사과', ?, ?) RETURNING id",
        (sid, uid, NOW),
    ).rows[0]["id"]


def add_progress(db, uid, cid):
    db.execute(
        "INSERT INTO card_progress (user_id, card_id, stage, due_date, last_reviewed_on) "
        "VALUES (?, ?, 0, '2026-11-03', '2026-11-02')",
        (uid, cid),
    )


def add_day(db, uid, sid):
    db.execute(
        "INSERT INTO review_days "
        "(user_id, subject_id, review_date, seen_count, known_count, new_count) "
        "VALUES (?, ?, '2026-11-02', 3, 2, 1)",
        (uid, sid),
    )


def test_progress_unique_per_user_and_card(db):
    uid, sid = seed(db)
    cid = add_card(db, uid, sid)
    add_progress(db, uid, cid)
    with pytest.raises(DatabaseError):
        add_progress(db, uid, cid)


def test_review_day_unique_per_user_subject_date(db):
    uid, sid = seed(db)
    add_day(db, uid, sid)
    with pytest.raises(DatabaseError):
        add_day(db, uid, sid)


def test_deleting_card_removes_progress_keeps_review_day(db):
    uid, sid = seed(db)
    cid = add_card(db, uid, sid)
    add_progress(db, uid, cid)
    add_day(db, uid, sid)
    db.execute("DELETE FROM cards WHERE id = ?", (cid,))
    assert db.execute("SELECT id FROM card_progress").rows == []
    assert len(db.execute("SELECT id FROM review_days").rows) == 1
    assert db.execute("SELECT new_count FROM review_days").rows[0]["new_count"] == 1
