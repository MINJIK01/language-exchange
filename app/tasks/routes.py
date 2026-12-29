from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth.service import InvalidName
from app.core.clock import Clock, local_today
from app.core.db import Database
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.subjects.access import (
    SubjectAccess,
    parse_subject_id,
    subject_member,
    writable_subject_member,
)
from app.subjects.service import SubjectNotFound
from app.tasks import service, submissions
from app.tasks.service import VISIBLE_ASSIGNMENT
from app.tasks.tags import compute_tag, late_days

router = APIRouter()

Db = Annotated[Database, Depends(get_db)]
Clk = Annotated[Clock, Depends(get_clock)]
Writable = Annotated[SubjectAccess, Depends(writable_subject_member)]
Member = Annotated[SubjectAccess, Depends(subject_member)]

SAVED_KEYS = {"created": "tasks.saved.created", "submitted": "tasks.saved.submitted"}


def _today(clock: Clock, access: SubjectAccess) -> date:
    return local_today(clock, str(access.user["timezone"]))


def _new_page(
    request: Request,
    access: SubjectAccess,
    title: str,
    description: str,
    due_date: str,
    error: str | None = None,
    status: int = 200,
) -> HTMLResponse:
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "title": title,
        "description": description,
        "due_date": due_date,
        "error": error,
    }
    return render(request, "tasks/new.html", context, status)


@router.get("/subjects/{subject_id}/tasks/new")
def new_form(request: Request, access: Writable, clock: Clk) -> HTMLResponse:
    tomorrow = _today(clock, access) + timedelta(days=1)
    return _new_page(request, access, "", "", tomorrow.isoformat())


@router.post("/subjects/{subject_id}/tasks/new")
def create(
    request: Request,
    access: Writable,
    db: Db,
    clock: Clk,
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    due_date: Annotated[str, Form()] = "",
) -> Response:
    try:
        due = date.fromisoformat(due_date) if due_date.isascii() else None
    except ValueError:
        due = None
    try:
        task = service.create_task(
            db,
            clock,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            title,
            description,
            due,
        )
    except InvalidName:
        key = "tasks.error.title"
    except service.InvalidDescription:
        key = "tasks.error.description"
    except service.InvalidDueDate:
        key = "tasks.error.due"
    except SubjectNotFound:
        raise HTTPException(404) from None
    else:
        url = f"/subjects/{access.subject['id']}/tasks/{task['id']}?saved=created"
        return RedirectResponse(url, status_code=303)
    return _new_page(request, access, title, description, due_date, key, 400)


@router.get("/subjects/{subject_id}/tasks/{task_id}")
def detail(
    request: Request,
    task_id: str,
    access: Member,
    db: Db,
    clock: Clk,
    saved: str | None = None,
) -> HTMLResponse:
    return _detail_page(request, task_id, access, db, clock, saved=saved)


def _detail_page(
    request: Request,
    task_id: str,
    access: SubjectAccess,
    db: Database,
    clock: Clock,
    saved: str | None = None,
    error: str | None = None,
    form: tuple[str, str] = ("", ""),
    status: int = 200,
) -> HTMLResponse:
    parsed = parse_subject_id(task_id)
    if parsed is None:
        raise HTTPException(404)
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    viewer_id = int(access.user["id"])  # type: ignore[arg-type]
    tasks = db.execute(
        "SELECT t.*, u.name AS creator_name FROM tasks t JOIN users u ON u.id = t.created_by"
        " WHERE t.id = ? AND t.subject_id = ?",
        (parsed, subject_id),
    ).rows
    if not tasks:
        raise HTTPException(404)
    task = tasks[0]
    service.ensure_assignments(db, clock, viewer_id, subject_id)
    today = _today(clock, access)
    due = date.fromisoformat(str(task["due_date"]))  # create_task always stores one
    assignments = db.execute(
        "SELECT a.user_id, a.status, a.first_submitted_on, u.name FROM task_assignments a"
        " JOIN tasks t ON t.id = a.task_id JOIN users u ON u.id = a.user_id"
        f" WHERE a.task_id = ? AND {VISIBLE_ASSIGNMENT} ORDER BY a.id",
        (parsed,),
    ).rows
    rows = []
    for a in assignments:
        first = a["first_submitted_on"]
        rows.append(
            {
                "name": a["name"],
                "user_id": a["user_id"],
                "tag": compute_tag(str(a["status"]), due, today, mine=a["user_id"] == viewer_id),
                "late_days": late_days(due, date.fromisoformat(str(first))) if first else 0,
            }
        )
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "access": access,
        "task": task,
        "rows": rows,
        "saved": saved if saved in SAVED_KEYS else None,
        "saved_keys": SAVED_KEYS,
        "error": error,
        "body": form[0],
        "link": form[1],
        "can_submit": False,
        "history": [],
    }
    mine = [a for a in assignments if a["user_id"] == viewer_id]
    if mine:
        own = submissions.find_assignment(db, parsed, subject_id, viewer_id)
        context["can_submit"] = own["status"] in submissions.SUBMITTABLE and not access.is_archived
        context["history"] = submissions.list_submissions(db, int(own["id"]))  # type: ignore[arg-type]
    return render(request, "tasks/detail.html", context, status)


@router.post("/subjects/{subject_id}/tasks/{task_id}/submit")
def submit(
    request: Request,
    task_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    body: Annotated[str, Form()] = "",
    link: Annotated[str, Form()] = "",
) -> Response:
    parsed = parse_subject_id(task_id)
    if parsed is None:
        raise HTTPException(404)
    try:
        submissions.submit(
            db,
            clock,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            parsed,
            body,
            link,
        )
    except submissions.NotAssigned:
        raise HTTPException(404) from None
    except submissions.NotSubmittable:
        raise HTTPException(409) from None
    except submissions.InvalidBody:
        key = "tasks.error.body"
    except submissions.InvalidLink:
        key = "tasks.error.link"
    else:
        url = f"/subjects/{access.subject['id']}/tasks/{parsed}?saved=submitted"
        return RedirectResponse(url, status_code=303)
    return _detail_page(
        request, task_id, access, db, clock, error=key, form=(body, link), status=400
    )
