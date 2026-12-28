from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.auth.session import current_user
from app.core.db import Value
from app.core.templating import render

router = APIRouter()


@router.get("/")
def today(
    request: Request, user: Annotated[dict[str, Value], Depends(current_user)]
) -> HTMLResponse:
    return render(request, "home/today.html", {"nav": "today", "user": user})
