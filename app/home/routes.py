from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.auth.session import current_user
from app.core.db import Database, Value
from app.core.deps import get_db
from app.core.templating import render
from app.subjects.overview import list_user_subjects

router = APIRouter()


@router.get("/")
def today(
    request: Request,
    user: Annotated[dict[str, Value], Depends(current_user)],
    db: Annotated[Database, Depends(get_db)],
) -> HTMLResponse:
    has_subjects = bool(list_user_subjects(db, int(user["id"])))  # type: ignore[arg-type]
    context = {"nav": "today", "user": user, "has_subjects": has_subjects}
    return render(request, "home/today.html", context)
