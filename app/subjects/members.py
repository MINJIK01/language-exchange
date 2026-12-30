"""Subject members: joining, leaving, removing and who can be added."""

from app.core.clock import Clock
from app.core.db import Database, Value
from app.subjects.service import (
    KINDS,
    ROLES,
    InvalidKind,
    InvalidRole,
    SubjectArchived,
    SubjectNotFound,
    get_subject,
)
from app.tasks.service import ensure_assignments


class NotCreator(Exception):
    """Only the creator of the subject may do this."""


class CreatorCannotLeave(Exception):
    """The creator cannot leave their own subject."""


class NotAMember(Exception):
    """The user is not an active member of the subject."""


class NotACandidate(Exception):
    """The user shares no active subject with the adder, or is already a member."""


def member_role(kind: str, chosen_role: str | None) -> str:
    """The role of a joining member: the chosen one for 'learn', helper for 'solo', else learner."""
    if kind not in KINDS:
        raise InvalidKind(kind)
    if kind == "learn":
        if chosen_role not in ROLES:
            raise InvalidRole(chosen_role)
        return chosen_role
    return "helper" if kind == "solo" else "learner"


def add_member(
    db: Database, clock: Clock, subject_id: int, user_id: int, role: str
) -> dict[str, Value]:
    """Join a subject. A user who left resumes the same row with the new role.

    A user who is already a member keeps their role. Raise SubjectNotFound if the
    subject does not exist and SubjectArchived if it is archived.
    """
    if role not in ROLES:
        raise InvalidRole(role)
    now = clock.now().isoformat()
    rows = db.execute(
        "INSERT INTO subject_members (subject_id, user_id, role, joined_at)"
        " SELECT id, ?, ?, ? FROM subjects WHERE id = ? AND archived_at IS NULL"
        " ON CONFLICT (subject_id, user_id) DO UPDATE SET"
        " role = CASE WHEN left_at IS NULL THEN role ELSE excluded.role END,"
        " joined_at = CASE WHEN left_at IS NULL THEN joined_at ELSE excluded.joined_at END,"
        " left_at = NULL"
        " RETURNING *",
        (user_id, role, now, subject_id),
    ).rows
    if rows:
        if rows[0]["role"] == "learner":
            ensure_assignments(db, clock, user_id, subject_id)
        return rows[0]
    if get_subject(db, subject_id) is None:
        raise SubjectNotFound(subject_id)
    raise SubjectArchived(subject_id)


def add_candidate(
    db: Database, clock: Clock, subject_id: int, adder_id: int, user_id: int, role: str
) -> dict[str, Value]:
    """Add a user the adder may add; raise NotACandidate otherwise."""
    if user_id not in {int(c["id"]) for c in list_candidates(db, subject_id, adder_id)}:
        raise NotACandidate(user_id)
    return add_member(db, clock, subject_id, user_id, role)


def _require_active_member(db: Database, subject_id: int, user_id: int) -> None:
    rows = db.execute(
        "SELECT id FROM subject_members WHERE subject_id = ? AND user_id = ? AND left_at IS NULL",
        (subject_id, user_id),
    ).rows
    if not rows:
        raise NotAMember(user_id)


def _raise_if_archived(db: Database, subject_id: int) -> None:
    subject = get_subject(db, subject_id)
    if subject is not None and subject["archived_at"] is not None:
        raise SubjectArchived(subject_id)


def _leave_statements(clock: Clock, subject_id: int, user_id: int):
    return (
        "UPDATE subject_members SET left_at = ?"
        " WHERE subject_id = ? AND user_id = ? AND left_at IS NULL"
        " AND EXISTS (SELECT 1 FROM subjects WHERE id = ? AND archived_at IS NULL)",
        (clock.now().isoformat(), subject_id, user_id, subject_id),
    )


def remove_member(db: Database, clock: Clock, subject_id: int, actor_id: int, user_id: int) -> None:
    """The creator removes a member and turns off every live invite of the subject."""
    subject = get_subject(db, subject_id)
    if subject is None or subject["created_by"] != actor_id:
        raise NotCreator(actor_id)
    if user_id == actor_id:
        raise CreatorCannotLeave(user_id)
    _require_active_member(db, subject_id, user_id)
    now = clock.now().isoformat()
    results = db.batch(
        [
            (
                "UPDATE subject_members SET left_at = ?"
                " WHERE subject_id = ? AND user_id = ? AND left_at IS NULL"
                " AND EXISTS (SELECT 1 FROM subjects WHERE id = ? AND archived_at IS NULL)",
                (now, subject_id, user_id, subject_id),
            ),
            (
                "UPDATE subject_invites SET revoked_at = ?"
                " WHERE subject_id = ? AND revoked_at IS NULL AND expires_at > ?"
                " AND EXISTS (SELECT 1 FROM subjects WHERE id = ? AND archived_at IS NULL)",
                (now, subject_id, now, subject_id),
            ),
        ]
    )
    if results[0].rows_affected == 0:
        _raise_if_archived(db, subject_id)


def leave_subject(db: Database, clock: Clock, subject_id: int, user_id: int) -> None:
    """Leave a subject; the creator cannot."""
    subject = get_subject(db, subject_id)
    if subject is not None and subject["created_by"] == user_id:
        raise CreatorCannotLeave(user_id)
    _require_active_member(db, subject_id, user_id)
    result = db.execute(*_leave_statements(clock, subject_id, user_id))
    if result.rows_affected == 0:
        _raise_if_archived(db, subject_id)


def list_members(db: Database, subject_id: int) -> list[dict[str, Value]]:
    """Active members with name and role, in join order."""
    return db.execute(
        "SELECT u.id AS user_id, u.name AS name, m.role AS role"
        " FROM subject_members m JOIN users u ON u.id = m.user_id"
        " WHERE m.subject_id = ? AND m.left_at IS NULL ORDER BY m.joined_at, m.id",
        (subject_id,),
    ).rows


def list_candidates(db: Database, subject_id: int, viewer_id: int) -> list[dict[str, Value]]:
    """People who share an active subject with the viewer and are not in this subject."""
    return db.execute(
        "SELECT u.id AS id, u.name AS name FROM users u"
        " WHERE u.id != ?"
        " AND EXISTS ("
        "  SELECT 1 FROM subjects s"
        "  JOIN subject_members a ON a.subject_id = s.id AND a.user_id = ? AND a.left_at IS NULL"
        "  JOIN subject_members b ON b.subject_id = s.id AND b.user_id = u.id"
        "  AND b.left_at IS NULL"
        "  WHERE s.archived_at IS NULL)"
        " AND NOT EXISTS ("
        "  SELECT 1 FROM subject_members c"
        "  WHERE c.subject_id = ? AND c.user_id = u.id AND c.left_at IS NULL)"
        " ORDER BY u.name, u.id",
        (viewer_id, viewer_id, subject_id),
    ).rows
