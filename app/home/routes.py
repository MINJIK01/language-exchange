from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.auth.session import current_user
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.subjects.overview import list_user_subjects
from app.tasks import buckets
from app.tasks.list_routes import rows_of
from app.tasks.queries import load_items
from app.tasks.service import ensure_assignments

router = APIRouter()


@router.get("/")
def today(
    request: Request,
    user: Annotated[dict[str, Value], Depends(current_user)],
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> HTMLResponse:
    uid = int(user["id"])  # type: ignore[arg-type]
    ensure_assignments(db, clock, uid)
    day = local_today(clock, str(user["timezone"]))
    items = load_items(db, uid, day)
    context = {
        "nav": "today",
        "user": user,
        "has_subjects": bool(list_user_subjects(db, uid)),
        "to_do": rows_of(items, buckets.NOW),
        "to_review": rows_of(items, buckets.TO_REVIEW, "?next=/"),
    }
    return render(request, "home/today.html", context)
