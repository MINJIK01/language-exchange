from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth.service import InvalidName
from app.core.clock import Clock
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.goals.service import current_goal
from app.subjects.access import SubjectAccess, parse_subject_id, writable_subject_member
from app.tasks import ranges, recurrence, recurrence_manage, service

router = APIRouter()

Db = Annotated[Database, Depends(get_db)]
Clk = Annotated[Clock, Depends(get_clock)]
Writable = Annotated[SubjectAccess, Depends(writable_subject_member)]


def _parse_date(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw) if raw.isascii() and raw else None
    except ValueError:
        return None


def _rec_id(raw: str) -> int:
    parsed = parse_subject_id(raw)
    if parsed is None:
        raise HTTPException(404)
    return parsed


def _editable(db: Database, clock: Clock, access: SubjectAccess, raw: str) -> dict[str, Value]:
    try:
        return recurrence_manage.find_editable(
            db,
            clock,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            _rec_id(raw),
        )
    except recurrence_manage.RecurrenceNotFound:
        raise HTTPException(404) from None


def _stoppable(db: Database, access: SubjectAccess, raw: str) -> dict[str, Value]:
    try:
        return recurrence_manage.find_stoppable(
            db,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            _rec_id(raw),
        )
    except recurrence_manage.RecurrenceNotFound:
        raise HTTPException(404) from None


def _edit_page(
    request: Request,
    db: Database,
    access: SubjectAccess,
    rec: dict[str, Value],
    values: dict,
    error: str | None = None,
    status: int = 200,
) -> HTMLResponse:
    goal = current_goal(db, int(access.subject["id"]))  # type: ignore[arg-type]
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "rec": rec,
        "goal": goal if goal and goal["total"] else None,
        "error": error,
        **values,
    }
    return render(request, "tasks/repeat_edit.html", context, status)


def _values_of(rec: dict[str, Value]) -> dict:
    return {
        "title": rec["title"],
        "description": rec["description"] or "",
        "question": rec["question"] or "",
        "days": set(recurrence.parse_weekdays_text(str(rec["weekdays"]))),
        "end": rec["end_date"] or "",
        "amount": "" if rec["per_amount"] is None else str(rec["per_amount"]),
    }


@router.get("/subjects/{subject_id}/repeats/{repeat_id}/edit")
def edit_form(
    request: Request, repeat_id: str, access: Writable, db: Db, clock: Clk
) -> HTMLResponse:
    rec = _editable(db, clock, access, repeat_id)
    return _edit_page(request, db, access, rec, _values_of(rec))


@router.post("/subjects/{subject_id}/repeats/{repeat_id}/edit")
def edit(
    request: Request,
    repeat_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    question: Annotated[str, Form()] = "",
    weekdays: Annotated[list[str] | None, Form()] = None,
    end_date: Annotated[str, Form()] = "",
    per_amount: Annotated[str, Form()] = "",
) -> Response:
    rec = _editable(db, clock, access, repeat_id)
    try:
        days = set(recurrence.parse_weekdays(weekdays or []))
    except recurrence.NoWeekdays:
        days = set()
    end = _parse_date(end_date)
    key = None
    amount = None
    try:
        amount = ranges.parse_number(per_amount)
    except ranges.InvalidRange:
        key = "tasks.error.repeat_amount"
    if key is None:
        try:
            if end_date and end is None:
                raise recurrence.InvalidEnd(end_date)
            recurrence_manage.update_recurrence(
                db,
                clock,
                int(access.user["id"]),  # type: ignore[arg-type]
                int(access.subject["id"]),  # type: ignore[arg-type]
                int(rec["id"]),  # type: ignore[arg-type]
                title,
                description,
                question,
                frozenset(days),
                end,
                amount,
            )
        except InvalidName:
            key = "tasks.error.title"
        except service.InvalidDescription:
            key = "tasks.error.description"
        except service.InvalidQuestion:
            key = "tasks.error.question"
        except recurrence.NoWeekdays:
            key = "tasks.error.repeat_no_weekdays"
        except recurrence.InvalidEnd:
            key = "tasks.error.repeat_end"
        except recurrence.InvalidAmount:
            key = "tasks.error.repeat_amount"
        except recurrence_manage.RecurrenceNotFound:
            raise HTTPException(404) from None
        else:
            url = f"/subjects/{access.subject['id']}?saved=recurrence_edited"
            return RedirectResponse(url, status_code=303)
    values = {
        "title": title,
        "description": description,
        "question": question,
        "days": days,
        "end": end_date,
        "amount": per_amount,
    }
    return _edit_page(request, db, access, rec, values, key, 400)


def _stop_page(
    request: Request, db: Database, clock: Clock, access: SubjectAccess, rec: dict[str, Value]
) -> HTMLResponse:
    count, comment_count = recurrence_manage.count_stoppable_tasks(
        db,
        clock,
        int(access.user["id"]),  # type: ignore[arg-type]
        int(access.subject["id"]),  # type: ignore[arg-type]
        int(rec["id"]),  # type: ignore[arg-type]
    )
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "rec": rec,
        "count": count,
        "comment_count": comment_count,
    }
    return render(request, "tasks/repeat_stop.html", context)


@router.get("/subjects/{subject_id}/repeats/{repeat_id}/stop")
def stop_form(
    request: Request, repeat_id: str, access: Writable, db: Db, clock: Clk
) -> HTMLResponse:
    rec = _stoppable(db, access, repeat_id)
    return _stop_page(request, db, clock, access, rec)


@router.post("/subjects/{subject_id}/repeats/{repeat_id}/stop")
def stop(request: Request, repeat_id: str, access: Writable, db: Db, clock: Clk) -> Response:
    rec = _stoppable(db, access, repeat_id)
    try:
        recurrence_manage.stop_recurrence(
            db,
            clock,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            int(rec["id"]),  # type: ignore[arg-type]
        )
    except recurrence_manage.RecurrenceNotFound:
        raise HTTPException(404) from None
    return RedirectResponse(
        f"/subjects/{access.subject['id']}?saved=recurrence_stopped", status_code=303
    )
