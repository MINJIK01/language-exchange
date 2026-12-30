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
from app.tasks import manage, service, submissions
from app.tasks.service import VISIBLE_ASSIGNMENT
from app.tasks.tags import compute_tag, late_days

router = APIRouter()

Db = Annotated[Database, Depends(get_db)]
Clk = Annotated[Clock, Depends(get_clock)]
Writable = Annotated[SubjectAccess, Depends(writable_subject_member)]
Member = Annotated[SubjectAccess, Depends(subject_member)]

SAVED_KEYS = {
    "created": "tasks.saved.created",
    "submitted": "tasks.saved.submitted",
    "edited": "tasks.saved.edited",
}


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
        "can_manage": task["created_by"] == viewer_id and not access.is_archived,
        "can_delete": task["created_by"] == viewer_id
        and not access.is_archived
        and not manage.has_submissions(db, parsed),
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


def _own_task(db: Database, access: SubjectAccess, task_id: str) -> tuple[int, dict]:
    parsed = parse_subject_id(task_id)
    if parsed is None:
        raise HTTPException(404)
    try:
        task = manage.find_own_task(
            db,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            parsed,
        )
    except manage.TaskNotFound:
        raise HTTPException(404) from None
    return parsed, task


def _edit_page(
    request: Request,
    access: SubjectAccess,
    task: dict,
    title: str,
    description: str,
    due_date: str,
    locked: bool,
    error: str | None = None,
    status: int = 200,
) -> HTMLResponse:
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "task": task,
        "title": title,
        "description": description,
        "due_date": due_date,
        "locked": locked,
        "error": error,
    }
    return render(request, "tasks/edit.html", context, status)


@router.get("/subjects/{subject_id}/tasks/{task_id}/edit")
def edit_form(request: Request, task_id: str, access: Writable, db: Db, clock: Clk) -> HTMLResponse:
    _, task = _own_task(db, access, task_id)
    locked = manage.due_is_locked(task, _today(clock, access))
    return _edit_page(
        request,
        access,
        task,
        str(task["title"]),
        str(task["description"]),
        str(task["due_date"]),
        locked,
    )


@router.post("/subjects/{subject_id}/tasks/{task_id}/edit")
def edit(
    request: Request,
    task_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    due_date: Annotated[str, Form()] = "",
) -> Response:
    parsed, task = _own_task(db, access, task_id)
    locked = manage.due_is_locked(task, _today(clock, access))
    try:
        due = date.fromisoformat(due_date) if due_date.isascii() and due_date else None
    except ValueError:
        due = None
    try:
        manage.update_task(
            db,
            clock,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            parsed,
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
    except manage.DueDateLocked:
        key = "tasks.error.due_locked"
    except manage.TaskNotFound:
        raise HTTPException(404) from None
    else:
        url = f"/subjects/{access.subject['id']}/tasks/{parsed}?saved=edited"
        return RedirectResponse(url, status_code=303)
    shown_due = str(task["due_date"]) if locked else due_date
    return _edit_page(request, access, task, title, description, shown_due, locked, key, 400)


@router.get("/subjects/{subject_id}/tasks/{task_id}/delete")
def delete_form(request: Request, task_id: str, access: Writable, db: Db) -> HTMLResponse:
    parsed, task = _own_task(db, access, task_id)
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "task": task,
        "error": None,
        "blocked": manage.has_submissions(db, parsed),
    }
    return render(request, "tasks/delete.html", context)


@router.post("/subjects/{subject_id}/tasks/{task_id}/delete")
def delete(request: Request, task_id: str, access: Writable, db: Db) -> Response:
    parsed, task = _own_task(db, access, task_id)
    try:
        manage.delete_task(
            db,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            parsed,
        )
    except manage.TaskNotFound:
        raise HTTPException(404) from None
    except manage.HasSubmissions:
        context = {
            "nav": "subjects",
            "subject": access.subject,
            "task": task,
            "error": "tasks.error.has_submissions",
            "blocked": True,
        }
        return render(request, "tasks/delete.html", context, 409)
    return RedirectResponse(f"/subjects/{access.subject['id']}?saved=task_deleted", status_code=303)
