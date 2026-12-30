from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.auth.session import current_user
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.tasks import queries
from app.tasks.service import ensure_assignments
from app.tasks.tags import compute_tag

router = APIRouter()


def build_rows(rows: list[dict[str, Value]], viewer_id: int, today: date) -> list[dict[str, Value]]:
    """Add the tag a viewer sees to each query row."""
    return [
        {
            **r,
            "tag": compute_tag(
                str(r["status"]),
                date.fromisoformat(str(r["due_date"])),
                today,
                mine=r["assignee_id"] == viewer_id,
            ),
        }
        for r in rows
    ]


@router.get("/tasks")
def all_tasks(
    request: Request,
    user: Annotated[dict[str, Value], Depends(current_user)],
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    page: str = "1",
) -> HTMLResponse:
    uid = int(user["id"])  # type: ignore[arg-type]
    number = int(page) if page.isascii() and page.isdigit() and 0 < int(page) < 10**6 else 1
    ensure_assignments(db, clock, uid)
    today = local_today(clock, str(user["timezone"]))
    approved, has_next = queries.list_approved(db, uid, number)
    context = {
        "nav": "today",
        "user": user,
        "to_do": build_rows(queries.list_to_do(db, uid), uid, today),
        "submitted": build_rows(queries.list_submitted(db, uid), uid, today),
        "approved": build_rows(approved, uid, today),
        "page": number,
        "has_next": has_next,
    }
    return render(request, "tasks/list.html", context)
