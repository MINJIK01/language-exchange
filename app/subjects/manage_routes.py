"""Managing participants: add, remove, leave, archive and unarchive.

Every change has a confirmation screen (GET, changes nothing) and a POST that does it.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.core.clock import Clock
from app.core.db import Database
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.subjects import members, service
from app.subjects.access import (
    SubjectAccess,
    parse_subject_id,
    subject_creator,
    writable_subject_creator,
    writable_subject_member,
)

router = APIRouter()

Db = Annotated[Database, Depends(get_db)]
Writable = Annotated[SubjectAccess, Depends(writable_subject_member)]
WritableCreator = Annotated[SubjectAccess, Depends(writable_subject_creator)]


def _subject_id(access: SubjectAccess) -> int:
    return int(access.subject["id"])  # type: ignore[arg-type]


def _confirm_page(
    request: Request, access: SubjectAccess, action: str, key: str, target: str | None = None
) -> HTMLResponse:
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "action": action,
        "title_key": f"subjects.manage.{key}.title",
        "body_key": f"subjects.manage.{key}.body",
        "submit_key": f"subjects.manage.{key}.submit",
        "target": target,
    }
    return render(request, "subjects/manage_confirm.html", context)


def _detail_url(access: SubjectAccess) -> str:
    return f"/subjects/{_subject_id(access)}"


def _manage_url(access: SubjectAccess, saved: str) -> str:
    return f"{_detail_url(access)}/manage?saved={saved}"


def _removable_member(db: Database, access: SubjectAccess, raw_user_id: str) -> dict:
    """The active non-creator member to remove; everything else is a 404."""
    user_id = parse_subject_id(raw_user_id)
    if user_id is None or user_id == access.user["id"]:
        raise HTTPException(404)
    for m in members.list_members(db, _subject_id(access)):
        if m["user_id"] == user_id:
            return m
    raise HTTPException(404)


@router.post("/subjects/{subject_id}/members")
def add_member(
    access: WritableCreator,
    db: Db,
    clock: Annotated[Clock, Depends(get_clock)],
    user_id: Annotated[str, Form()] = "",
    role: Annotated[str, Form()] = "",
) -> Response:
    target = parse_subject_id(user_id)
    if target is None:
        raise HTTPException(404)
    try:
        if target not in {
            int(c["id"])
            for c in members.list_candidates(
                db,
                _subject_id(access),
                int(access.user["id"]),  # type: ignore[arg-type]
            )
        }:
            raise HTTPException(404)
        try:
            stored_role = members.member_role(str(access.subject["kind"]), role or None)
        except (service.InvalidKind, service.InvalidRole):
            raise HTTPException(400) from None
        members.add_candidate(
            db,
            clock,
            _subject_id(access),
            int(access.user["id"]),  # type: ignore[arg-type]
            target,
            stored_role,
        )
    except members.NotACandidate:
        raise HTTPException(404) from None
    except service.SubjectArchived:
        raise HTTPException(409) from None
    except service.SubjectNotFound:
        raise HTTPException(404) from None
    return RedirectResponse(_manage_url(access, "member_added"), status_code=303)


@router.get("/subjects/{subject_id}/members/{user_id}/remove")
def remove_confirm(request: Request, user_id: str, access: WritableCreator, db: Db) -> Response:
    member = _removable_member(db, access, user_id)
    action = f"{_detail_url(access)}/members/{member['user_id']}/remove"
    return _confirm_page(request, access, action, "remove", str(member["name"]))


@router.post("/subjects/{subject_id}/members/{user_id}/remove")
def remove(
    user_id: str, access: WritableCreator, db: Db, clock: Annotated[Clock, Depends(get_clock)]
) -> Response:
    member = _removable_member(db, access, user_id)
    try:
        members.remove_member(
            db,
            clock,
            _subject_id(access),
            int(access.user["id"]),  # type: ignore[arg-type]
            int(member["user_id"]),  # type: ignore[arg-type]
        )
    except (members.NotAMember, members.CreatorCannotLeave, members.NotCreator):
        raise HTTPException(404) from None
    return RedirectResponse(_manage_url(access, "member_removed"), status_code=303)


def _leaver(access: Writable) -> SubjectAccess:
    if access.is_creator:
        raise HTTPException(404)
    return access


Leaver = Annotated[SubjectAccess, Depends(_leaver)]


@router.get("/subjects/{subject_id}/leave")
def leave_confirm(request: Request, access: Leaver) -> Response:
    return _confirm_page(request, access, f"{_detail_url(access)}/leave", "leave")


@router.post("/subjects/{subject_id}/leave")
def leave(access: Leaver, db: Db, clock: Annotated[Clock, Depends(get_clock)]) -> Response:
    try:
        members.leave_subject(
            db,
            clock,
            _subject_id(access),
            int(access.user["id"]),  # type: ignore[arg-type]
        )
    except (members.NotAMember, members.CreatorCannotLeave):
        raise HTTPException(404) from None
    return RedirectResponse("/subjects", status_code=303)


@router.get("/subjects/{subject_id}/archive")
def archive_confirm(request: Request, access: WritableCreator) -> Response:
    return _confirm_page(request, access, f"{_detail_url(access)}/archive", "archive")


@router.post("/subjects/{subject_id}/archive")
def archive(
    access: WritableCreator, db: Db, clock: Annotated[Clock, Depends(get_clock)]
) -> Response:
    service.archive_subject(db, clock, _subject_id(access))
    return RedirectResponse(_manage_url(access, "archived"), status_code=303)


def _archived_creator(
    access: Annotated[SubjectAccess, Depends(subject_creator)],
) -> SubjectAccess:
    if not access.is_archived:
        raise HTTPException(409)
    return access


ArchivedCreator = Annotated[SubjectAccess, Depends(_archived_creator)]


@router.get("/subjects/{subject_id}/unarchive")
def unarchive_confirm(request: Request, access: ArchivedCreator) -> Response:
    return _confirm_page(request, access, f"{_detail_url(access)}/unarchive", "unarchive")


@router.post("/subjects/{subject_id}/unarchive")
def unarchive(
    access: ArchivedCreator, db: Db, clock: Annotated[Clock, Depends(get_clock)]
) -> Response:
    service.unarchive_subject(db, clock, _subject_id(access))
    return RedirectResponse(_manage_url(access, "unarchived"), status_code=303)
