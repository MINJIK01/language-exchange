import base64

import pytest

from app.core.config import load_settings, vapid_public_key
from tests.core.test_goals_migration import NOW, seed


def test_four_tables_and_unique_constraints(db):
    uid, _ = seed(db)
    names = {
        r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").rows
    }
    assert {"push_devices", "push_prefs", "push_pending", "push_deadline_sent"} <= names
    dev = (
        "INSERT INTO push_devices (user_id, device_key, endpoint, p256dh, auth, created_at) "
        "VALUES (?, ?, ?, 'p', 'a', ?)"
    )
    db.execute(dev, (uid, "k", "e", NOW))
    sent = "INSERT INTO push_deadline_sent (user_id, date) VALUES (?, '2026-01-02')"
    db.execute(sent, (uid,))
    # device_key는 다르게, endpoint만 같게 넣어 endpoint 유일 제약만 확인한다
    for sql, args in ((dev, (uid, "k2", "e", NOW)), (sent, (uid,))):
        with pytest.raises(Exception, match="(?i)unique|constraint"):
            db.execute(sql, args)
    db.execute("INSERT INTO push_prefs (user_id, kind, enabled) VALUES (?, 'comment', 0)", (uid,))
    db.execute(
        "INSERT INTO push_pending (user_id, kind, created_at) VALUES (?, 'comment', ?)", (uid, NOW)
    )


def test_settings_without_vapid_key():
    s = load_settings({"SESSION_SECRET": "s", "INVITE_CODE": "i"})
    assert s.vapid_private_key is None and s.cron_secret is None


def test_public_key_from_private_key():
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key = ec.generate_private_key(ec.SECP256R1())
    raw = key.private_numbers().private_value.to_bytes(32, "big")
    private = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    s = load_settings(
        {
            "SESSION_SECRET": "s",
            "INVITE_CODE": "i",
            "VAPID_PRIVATE_KEY": private,
            "CRON_SECRET": "c",
        }
    )
    expected = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    assert (
        vapid_public_key(s.vapid_private_key)
        == base64.urlsafe_b64encode(expected).rstrip(b"=").decode()
    )


def test_device_key_unique(db):
    uid, _ = seed(db)
    sql = (
        "INSERT INTO push_devices (user_id, device_key, endpoint, p256dh, auth, created_at) "
        "VALUES (?, 'k', ?, 'p', 'a', ?)"
    )
    db.execute(sql, (uid, "e1", NOW))
    with pytest.raises(Exception, match="(?i)unique|constraint"):
        db.execute(sql, (uid, "e2", NOW))


def test_delete_task_and_comment_with_pending_push(db):
    uid, sid = seed(db)
    tid = db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, created_at) "
        "VALUES (?, ?, '할 일', ?) RETURNING id",
        (sid, uid, NOW),
    ).rows[0]["id"]
    cid = db.execute(
        "INSERT INTO task_comments (task_id, user_id, body, created_at) "
        "VALUES (?, ?, '댓글', ?) RETURNING id",
        (tid, uid, NOW),
    ).rows[0]["id"]
    db.execute(
        "INSERT INTO push_pending (user_id, kind, subject_id, task_id, comment_id, created_at) "
        "VALUES (?, 'comment', ?, ?, ?, ?)",
        (uid, sid, tid, cid, NOW),
    )
    db.execute("DELETE FROM task_comments WHERE id = ?", (cid,))
    db.execute("DELETE FROM tasks WHERE id = ?", (tid,))
    assert db.execute("SELECT COUNT(*) AS n FROM push_pending").rows[0]["n"] == 1
