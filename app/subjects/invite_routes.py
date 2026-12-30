"""Invite links: the /invite/<token> screens and creating or turning off links."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth.join import register
from app.auth.service import get_user_by_name
from app.auth.session import optional_user
from app.core.clock import Clock
from app.core.config import Settings
from app.core.db import Database, DatabaseError, Value
from app.core.deps import get_clock, get_db, get_settings
from app.core.templating import render
from app.subjects import invites, members, service
from app.subjects.access import (
    SubjectAccess,
    find_access,
    parse_subject_id,
    writable_subject_creator,
)
from app.subjects.routes import _manage_page, role_label_key
from app.tasks.service import ensure_assignments

router = APIRouter()

OptionalUser = Annotated[dict[str, Value] | None, Depends(optional_user)]


def _gone(request: Request) -> Response:
    """The one answer for an ended, turned off, archived or unknown link."""
    context = {"title": "invite.gone.title", "body": "invite.gone.body"}
    return render(request, "error.html", context, status_code=404)


def _page(
    request: Request,
    token: str,
    invite: dict[str, Value],
    user: dict[str, Value] | None,
    name: str = "",
    error: str | None = None,
    status: int = 200,
) -> Response:
    kind = str(invite["kind"])
    role = members.member_role(kind, str(invite["role"]))
    context = {
        "token": token,
        "subject_name": invite["subject_name"],
        "role_key": role_label_key(kind, role),
        "user": user,
        "name": name,
        "error": error,
    }
    return render(request, "invite/page.html", context, status_code=status)


def _subject_url(invite: dict[str, Value]) -> str:
    return f"/subjects/{invite['subject_id']}"


@router.get("/invite/{token}")
def invite_page(
    request: Request,
    token: str,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    user: OptionalUser,
) -> Response:
    invite = invites.find_live_invite(db, clock, token)
    if invite is None:
        return _gone(request)
    if user is not None and find_access(db, int(invite["subject_id"]), user):  # type: ignore[arg-type]
        return RedirectResponse(_subject_url(invite), status_code=303)
    return _page(request, token, invite, user)


@router.post("/invite/{token}")
def accept(
    request: Request,
    token: str,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
    user: OptionalUser,
    name: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    timezone: Annotated[str | None, Form()] = None,
) -> Response:
    invite = invites.find_live_invite(db, clock, token)
    if invite is None:
        return _gone(request)
    subject_id = int(invite["subject_id"])  # type: ignore[arg-type]
    if user is None:
        role = members.member_role(str(invite["kind"]), str(invite["role"]))
        try:
            response = register(
                request,
                db,
                clock,
                settings,
                name,
                password,
                timezone,
                extra=[invites.join_statement(clock, token, subject_id, role)],
                success_url=_subject_url(invite),
                form=lambda req, entered, error, status: _page(
                    req, token, invite, None, entered, error, status
                ),
            )
            if response.status_code == 303:
                created = get_user_by_name(db, name)
                if created is not None:
                    ensure_assignments(db, clock, int(created["id"]), subject_id)  # type: ignore[arg-type]
            return response
        except DatabaseError:
            # The link may have ended after the check; the batch then created no user.
            if invites.find_live_invite(db, clock, token) is None:
                return _gone(request)
            raise
    if find_access(db, subject_id, user) is None:
        role = members.member_role(str(invite["kind"]), str(invite["role"]))
        try:
            members.add_member(db, clock, subject_id, int(user["id"]), role)  # type: ignore[arg-type]
        except (service.SubjectNotFound, service.SubjectArchived):
            return _gone(request)
    return RedirectResponse(_subject_url(invite), status_code=303)


@router.post("/subjects/{subject_id}/invites")
def create_invite(
    request: Request,
    access: Annotated[SubjectAccess, Depends(writable_subject_creator)],
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    role: Annotated[str, Form()] = "",
) -> HTMLResponse:
    try:
        token, _ = invites.create_invite(
            db,
            clock,
            int(access.subject["id"]),
            role or None,  # type: ignore[arg-type]
        )
    except service.InvalidRole:
        return _manage_page(request, access, db, "subjects.role.invalid", status=400)
    url = f"{str(request.base_url).rstrip('/')}/invite/{token}"
    return _manage_page(request, access, db, new_invite_url=url)


@router.post("/subjects/{subject_id}/invites/{invite_id}/revoke")
def revoke_invite(
    access: Annotated[SubjectAccess, Depends(writable_subject_creator)],
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    invite_id: str,
) -> Response:
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    parsed = parse_subject_id(invite_id)
    if parsed is None or not invites.revoke_invite(db, clock, subject_id, parsed):
        raise HTTPException(404)
    return RedirectResponse(f"/subjects/{subject_id}/manage?saved=invite_revoked", status_code=303)
