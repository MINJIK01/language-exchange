"""Invite links: only the SHA-256 hash of a token is stored, and a link lives 7 days."""

import hashlib
import secrets
from datetime import timedelta

from app.core.clock import Clock
from app.core.db import Database, Statement, Value
from app.subjects.members import member_role
from app.subjects.service import get_subject

INVITE_LIFETIME = timedelta(days=7)

_LIVE = "i.revoked_at IS NULL AND i.expires_at > ? AND s.archived_at IS NULL"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_invite(
    db: Database, clock: Clock, subject_id: int, chosen_role: str | None
) -> tuple[str, dict[str, Value]]:
    """Create a link for a subject; return the raw token (shown once) and the stored row.

    The stored role follows the kind of the subject: the chosen one for 'learn'.
    """
    subject = get_subject(db, subject_id)
    if subject is None:
        raise LookupError(subject_id)
    role = member_role(str(subject["kind"]), chosen_role)
    now = clock.now()
    token = secrets.token_urlsafe(32)
    rows = db.execute(
        "INSERT INTO subject_invites (subject_id, token_hash, role, created_at, expires_at)"
        " VALUES (?, ?, ?, ?, ?) RETURNING *",
        (subject_id, hash_token(token), role, now.isoformat(), (now + INVITE_LIFETIME).isoformat()),
    ).rows
    return token, rows[0]


def find_live_invite(db: Database, clock: Clock, token: str) -> dict[str, Value] | None:
    """The invite and its subject's name and kind, unless it is expired, off or archived."""
    rows = db.execute(
        "SELECT i.id AS id, i.subject_id AS subject_id, i.role AS role,"
        " s.name AS subject_name, s.kind AS kind"
        " FROM subject_invites i JOIN subjects s ON s.id = i.subject_id"
        f" WHERE i.token_hash = ? AND {_LIVE}",
        (hash_token(token), clock.now().isoformat()),
    ).rows
    return rows[0] if rows else None


def list_live_invites(db: Database, clock: Clock, subject_id: int) -> list[dict[str, Value]]:
    return db.execute(
        "SELECT i.id AS id, i.role AS role, i.expires_at AS expires_at"
        " FROM subject_invites i JOIN subjects s ON s.id = i.subject_id"
        f" WHERE i.subject_id = ? AND {_LIVE} ORDER BY i.id DESC",
        (subject_id, clock.now().isoformat()),
    ).rows


def revoke_invite(db: Database, clock: Clock, subject_id: int, invite_id: int) -> bool:
    """Turn a live invite of the subject off; False if there is no such live invite."""
    now = clock.now().isoformat()
    rows = db.execute(
        "UPDATE subject_invites SET revoked_at = ?"
        " WHERE id = ? AND subject_id = ? AND revoked_at IS NULL AND expires_at > ?"
        " RETURNING id",
        (now, invite_id, subject_id, now),
    ).rows
    return bool(rows)


def join_statement(clock: Clock, token: str, subject_id: int, role: str) -> Statement:
    """Add the user created by the previous statement of a batch to the subject.

    If the invite stopped being live in the meantime the subject_id is NULL, so the insert
    violates NOT NULL and the whole batch, user included, is rolled back.
    """
    now = clock.now().isoformat()
    return (
        "INSERT INTO subject_members (subject_id, user_id, role, joined_at)"
        " SELECT (SELECT s.id"
        " FROM subject_invites i JOIN subjects s ON s.id = i.subject_id"
        f" WHERE i.token_hash = ? AND s.id = ? AND {_LIVE}),"
        " last_insert_rowid(), ?, ?",
        (hash_token(token), subject_id, now, role, now),
    )
