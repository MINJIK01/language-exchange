"""Setting and changing the final goal of a subject (creator only)."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.core.clock import Clock, local_today
from app.core.db import Database
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.goals import achievements, service
from app.push import notify
from app.subjects.access import (
    SubjectAccess,
    parse_subject_id,
    subject_member,
    writable_subject_creator,
    writable_subject_member,
)
from app.tasks import cards, submissions
from app.tasks.tags import Tag, compute_tag

router = APIRouter()

logger = logging.getLogger(__name__)

Creator = Annotated[SubjectAccess, Depends(writable_subject_creator)]


def _values(goal: dict | None) -> dict[str, str]:
    if goal is None:
        return {"text": "", "date": "", "total": "", "unit": ""}
    return {
        "text": str(goal["text"]),
        "date": str(goal["target_date"] or ""),
        "total": "" if goal["total"] is None else str(goal["total"]),
        "unit": str(goal["unit"] or ""),
    }


def _page(
    request: Request,
    access: SubjectAccess,
    db: Database,
    values: dict[str, str] | None = None,
    mode: str = "new",
    error: str | None = None,
    status: int = 200,
) -> HTMLResponse:
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    current = service.current_goal(db, subject_id)
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "current": current,
        "goal": values if values is not None else _values(current),
        "mode": mode if current else "new",
        "error": error,
    }
    return render(request, "goals/form.html", context, status_code=status)


@router.get("/subjects/{subject_id}/goal")
def goal_form(
    request: Request, access: Creator, db: Annotated[Database, Depends(get_db)]
) -> HTMLResponse:
    return _page(request, access, db, mode="edit")


@router.post("/subjects/{subject_id}/goal")
def set_goal(
    request: Request,
    access: Creator,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    mode: Annotated[str, Form()] = "edit",
    goal_text: Annotated[str, Form()] = "",
    goal_date: Annotated[str, Form()] = "",
    goal_total: Annotated[str, Form()] = "",
    goal_unit: Annotated[str, Form()] = "",
) -> Response:
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    user_id = int(access.user["id"])  # type: ignore[arg-type]
    values = {"text": goal_text, "date": goal_date, "total": goal_total, "unit": goal_unit}
    mode = "new" if mode == "new" else "edit"
    try:
        goal = service.validate_goal(goal_text, goal_date, goal_total, goal_unit)
        if mode == "new":
            service.replace_goal(db, clock, user_id, subject_id, goal)
        else:
            service.edit_goal(db, clock, user_id, subject_id, goal)
    except service.GoalError as e:
        return _page(request, access, db, values, mode, e.key, 400)
    saved = "goal_new" if mode == "new" else "goal_edit"
    return RedirectResponse(f"/subjects/{subject_id}/manage?saved={saved}", status_code=303)


Member = Annotated[SubjectAccess, Depends(subject_member)]
Writable = Annotated[SubjectAccess, Depends(writable_subject_member)]


def _notify(request: Request, db: Database, clock: Clock, send, *args) -> None:
    """Notify after a saved change; with no key, or on any failure, do nothing."""
    sender = request.app.state.push_sender
    if sender is None:
        return
    try:
        send(db, clock, request.app.state.translator, sender, *args)
    except Exception as exc:
        logger.warning("Notification failed: %s", type(exc).__name__)


def _goal_id(access: SubjectAccess, db: Database, raw: str) -> int:
    parsed = parse_subject_id(raw)
    if parsed is None or achievements.find_goal(db, int(access.subject["id"]), parsed) is None:  # type: ignore[arg-type]
        raise HTTPException(404)
    return parsed


def _achievement_page(
    request: Request,
    access: SubjectAccess,
    db: Database,
    clock: Clock,
    goal_id: int,
    error: str | None = None,
    form: tuple[str, str] = ("", ""),
    comment: tuple[int | None, str, str] = (None, "", ""),
    status: int = 200,
) -> HTMLResponse:
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    viewer_id = int(access.user["id"])  # type: ignore[arg-type]
    tz = str(access.user["timezone"])
    goal = achievements.find_goal(db, subject_id, goal_id)
    current = goal is not None and goal["ended_at"] is None
    is_learner = access.member["role"] == "learner"
    mine = achievements.my_status(db, goal_id, viewer_id)
    can_submit = (
        is_learner and current and not access.is_archived and mine in submissions.SUBMITTABLE
    )
    today = local_today(clock, tz)
    people = [
        cards.Person(
            int(p["user_id"]),  # type: ignore[arg-type]
            str(p["name"]),
            str(p["status"]),
            Tag("tag-gray", "clock", "tasks.tag.not_submitted")
            if p["status"] == "todo"
            else compute_tag(str(p["status"]), today, today, mine=False),
        )
        for p in achievements.learners(db, subject_id, goal_id)
    ]
    base = f"/subjects/{subject_id}/goals/{goal_id}"
    own = None
    if is_learner:
        own = {
            "history": achievements.list_submissions(db, goal_id, viewer_id, tz),
            "can_submit": can_submit,
            "action": f"{base}/achievement",
            "body": form[0],
            "link": form[1],
            "body_key": "goals.achievement.body",
            "button_key": "goals.achievement.button",
            "done": mine == "approved",
        }
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "access": access,
        "goal": goal,
        "summary": achievements.summary(db, subject_id, goal_id),
        "cards": cards.build(
            people,
            achievements.others_submissions(db, goal_id, viewer_id, tz),
            viewer_id,
            not access.is_archived,
            lambda submission_id, action: f"{base}/achievements/{submission_id}/{action}",
            comment[0],
            comment[2],
            own,
            mine if is_learner else None,
            can_redo=current,
        ),
        "error": error,
    }
    return render(request, "goals/achievement.html", context, status)


@router.get("/subjects/{subject_id}/goals/{goal_id}/achievement")
def achievement_page(
    request: Request,
    goal_id: str,
    access: Member,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> HTMLResponse:
    return _achievement_page(request, access, db, clock, _goal_id(access, db, goal_id))


@router.post("/subjects/{subject_id}/goals/{goal_id}/achievement")
def achievement_submit(
    request: Request,
    goal_id: str,
    access: Writable,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    body: Annotated[str, Form()] = "",
    link: Annotated[str, Form()] = "",
) -> Response:
    gid = _goal_id(access, db, goal_id)
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    try:
        achievements.submit(
            db,
            clock,
            int(access.user["id"]),  # type: ignore[arg-type]
            subject_id,
            gid,
            body,
            link,
        )
    except achievements.NotLearner:
        raise HTTPException(404) from None
    except achievements.NotSubmittable:
        raise HTTPException(409) from None
    except achievements.InvalidBody:
        key = "goals.achievement.error_body"
    except achievements.InvalidLink:
        key = "goals.achievement.error_link"
    else:
        _notify(request, db, clock, notify.notify_goal_submitted, gid, access.user["id"])
        return RedirectResponse(f"/subjects/{subject_id}/goals/{gid}/achievement", status_code=303)
    return _achievement_page(request, access, db, clock, gid, key, (body, link), status=400)


def _achievement_review(
    request: Request,
    action: str,
    goal_id: str,
    submission_id: str,
    access: SubjectAccess,
    db: Database,
    clock: Clock,
    comment: str,
) -> Response:
    gid = _goal_id(access, db, goal_id)
    sid = parse_subject_id(submission_id)
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    viewer_id = int(access.user["id"])  # type: ignore[arg-type]
    found = achievements.find_submission(db, subject_id, gid, sid) if sid else None
    if found is None or found["user_id"] == viewer_id:
        raise HTTPException(404)
    try:
        achievements.review(db, clock, viewer_id, subject_id, gid, int(sid), action, comment)  # type: ignore[arg-type]
    except achievements.InvalidComment:
        key = "tasks.review.error_reason" if action == "redo" else "tasks.review.error_comment"
        return _achievement_page(
            request, access, db, clock, gid, key, comment=(sid, action, comment), status=400
        )
    except achievements.Stale:
        return _achievement_page(request, access, db, clock, gid, "tasks.review.stale", status=409)
    _notify(
        request,
        db,
        clock,
        notify.notify_goal_reviewed,
        gid,
        found["user_id"],
        viewer_id,
        action == "redo",
    )
    return RedirectResponse(f"/subjects/{subject_id}/goals/{gid}/achievement", status_code=303)


@router.post("/subjects/{subject_id}/goals/{goal_id}/achievements/{submission_id}/approve")
def achievement_approve(
    request: Request,
    goal_id: str,
    submission_id: str,
    access: Writable,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    comment: Annotated[str, Form()] = "",
) -> Response:
    return _achievement_review(
        request, "approve", goal_id, submission_id, access, db, clock, comment
    )


@router.post("/subjects/{subject_id}/goals/{goal_id}/achievements/{submission_id}/redo")
def achievement_redo(
    request: Request,
    goal_id: str,
    submission_id: str,
    access: Writable,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    comment: Annotated[str, Form()] = "",
) -> Response:
    return _achievement_review(request, "redo", goal_id, submission_id, access, db, clock, comment)
