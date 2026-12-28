"""Who may open a subject: the one place every subject URL checks participation."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException

from app.auth.session import current_user
from app.core.db import Database, Value
from app.core.deps import get_db


@dataclass(frozen=True)
class SubjectAccess:
    """The subject, the viewer's member row and the viewer."""

    subject: dict[str, Value]
    member: dict[str, Value]
    user: dict[str, Value]

    @property
    def is_creator(self) -> bool:
        return self.subject["created_by"] == self.user["id"]

    @property
    def is_archived(self) -> bool:
        return self.subject["archived_at"] is not None


def find_access(db: Database, subject_id: int, user: dict[str, Value]) -> SubjectAccess | None:
    """The user's access if they currently take part in the subject, else None."""
    subjects = db.execute("SELECT * FROM subjects WHERE id = ?", (subject_id,)).rows
    if not subjects:
        return None
    members = db.execute(
        "SELECT * FROM subject_members WHERE subject_id = ? AND user_id = ? AND left_at IS NULL",
        (subject_id, user["id"]),
    ).rows
    if not members:
        return None
    return SubjectAccess(subjects[0], members[0], user)


MAX_SUBJECT_ID = 2**63 - 1


def parse_subject_id(raw: str) -> int | None:
    """The id if raw is a plain integer in 1..2**63-1, else None."""
    if not (raw.isascii() and raw.isdigit()):
        return None
    value = int(raw)
    return value if 1 <= value <= MAX_SUBJECT_ID else None


def subject_member(
    subject_id: str,
    user: Annotated[dict[str, Value], Depends(current_user)],
    db: Annotated[Database, Depends(get_db)],
) -> SubjectAccess:
    """A current participant; everyone else, and a missing subject, gets the same 404."""
    parsed = parse_subject_id(subject_id)
    access = find_access(db, parsed, user) if parsed is not None else None
    if access is None:
        raise HTTPException(404)
    return access


def subject_creator(
    access: Annotated[SubjectAccess, Depends(subject_member)],
) -> SubjectAccess:
    """The creator only; other participants get 404."""
    if not access.is_creator:
        raise HTTPException(404)
    return access


def _reject_archived(access: SubjectAccess) -> SubjectAccess:
    if access.is_archived:
        raise HTTPException(409)
    return access


def writable_subject_member(
    access: Annotated[SubjectAccess, Depends(subject_member)],
) -> SubjectAccess:
    """A participant of an active subject; changes to an archived one get 409."""
    return _reject_archived(access)


def writable_subject_creator(
    access: Annotated[SubjectAccess, Depends(subject_creator)],
) -> SubjectAccess:
    """The creator of an active subject; changes to an archived one get 409."""
    return _reject_archived(access)
