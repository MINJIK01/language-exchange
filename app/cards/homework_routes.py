"""The screen for giving homework made of study cards."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth.service import InvalidName
from app.cards.routes import Clk, Db, Writable, _notify, _sid, _uid
from app.cards.service import CardNotFound
from app.core.clock import local_today
from app.core.db import Database
from app.core.templating import render
from app.push import notify
from app.subjects.access import SubjectAccess, parse_subject_id
from app.subjects.service import SubjectNotFound
from app.tasks import card_homework, service

router = APIRouter()

SHOWN_CARDS = 200
RECENT_PICK = 10


def _page(
    request: Request,
    access: SubjectAccess,
    db: Database,
    kind: str,
    picked: set[int],
    due_date: str,
    title: str = "",
    description: str = "",
    error: str | None = None,
    status: int = 200,
) -> HTMLResponse:
    cards = db.execute(
        "SELECT id, front, back FROM cards WHERE subject_id = ? ORDER BY id DESC LIMIT ?",
        (_sid(access), SHOWN_CARDS),
    ).rows
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "cards": cards,
        "kind": kind,
        "picked": picked,
        "due_date": due_date,
        "title": title,
        "description": description,
        "error": error,
        "max_cards": card_homework.MAX_CARDS,
        "recent": RECENT_PICK,
        "open_extra": bool(title or description),
    }
    return render(request, "cards/homework.html", context, status)


@router.get("/subjects/{subject_id}/cards/homework")
def homework_form(request: Request, access: Writable, db: Db, clock: Clk) -> HTMLResponse:
    tomorrow = local_today(clock, str(access.user["timezone"])) + timedelta(days=1)
    return _page(request, access, db, "sentence", set(), tomorrow.isoformat())


@router.post("/subjects/{subject_id}/cards/homework")
def homework_create(
    request: Request,
    access: Writable,
    db: Db,
    clock: Clk,
    kind: Annotated[str, Form()] = "sentence",
    card_ids: Annotated[list[str] | None, Form()] = None,
    due_date: Annotated[str, Form()] = "",
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
) -> Response:
    parsed = [parse_subject_id(raw) for raw in card_ids or []]
    ids = [i for i in parsed if i is not None]
    picked = set(ids)

    def again(key: str) -> HTMLResponse:
        return _page(request, access, db, kind, picked, due_date, title, description, key, 400)

    if kind not in card_homework.KINDS:
        raise HTTPException(404)
    if len(ids) != len(parsed):
        raise HTTPException(404)
    try:
        due = date.fromisoformat(due_date) if due_date.isascii() and due_date else None
    except ValueError:
        due = None
    try:
        task = card_homework.create_card_homework(
            db, clock, _sid(access), _uid(access), kind, ids, due, title, description
        )
    except card_homework.InvalidCardHomework:
        return again("tasks.card_homework.error_count")
    except CardNotFound:
        return again("tasks.card_homework.error_gone")
    except InvalidName:
        return again("tasks.error.title")
    except service.InvalidDescription:
        return again("tasks.error.description")
    except service.InvalidDueDate:
        return again("tasks.error.due")
    except (SubjectNotFound, card_homework.CardsNotEnabled):
        raise HTTPException(404) from None
    _notify(request, db, clock, notify.notify_task_created, task["id"], _uid(access))
    return RedirectResponse(f"/subjects/{_sid(access)}/tasks/{task['id']}?saved=created", 303)
