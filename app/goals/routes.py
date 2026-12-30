"""Setting and changing the final goal of a subject (creator only)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.core.clock import Clock
from app.core.db import Database
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.goals import service
from app.subjects.access import SubjectAccess, writable_subject_creator

router = APIRouter()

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
