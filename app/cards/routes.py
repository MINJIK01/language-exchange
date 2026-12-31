from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.cards import service, view
from app.core.clock import Clock
from app.core.db import Database
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.subjects.access import SubjectAccess, parse_subject_id, subject_member
from app.tasks.times import local_date

router = APIRouter()

Db = Annotated[Database, Depends(get_db)]
Clk = Annotated[Clock, Depends(get_clock)]

ERROR_KEYS = {
    "front": "cards.error.front",
    "back": "cards.error.back",
    "example": "cards.error.example",
    "memo": "cards.error.memo",
    "reading": "cards.error.reading",
}
SAVED_KEYS = {"filled": "cards.saved.filled"}


def card_subject(
    access: Annotated[SubjectAccess, Depends(subject_member)],
) -> SubjectAccess:
    """A participant of a subject that uses cards; anything else is a 404."""
    if not access.subject["cards_enabled"]:
        raise HTTPException(404)
    return access


def writable_card_subject(
    access: Annotated[SubjectAccess, Depends(card_subject)],
) -> SubjectAccess:
    if access.is_archived:
        raise HTTPException(409)
    return access


Readable = Annotated[SubjectAccess, Depends(card_subject)]
Writable = Annotated[SubjectAccess, Depends(writable_card_subject)]


def _sid(access: SubjectAccess) -> int:
    return int(access.subject["id"])  # type: ignore[arg-type]


def _uid(access: SubjectAccess) -> int:
    return int(access.user["id"])  # type: ignore[arg-type]


def _new_page(
    request: Request,
    access: SubjectAccess,
    values: dict[str, str],
    error: str | None = None,
    added: str = "",
    existing_id: int | None = None,
    status: int = 200,
) -> HTMLResponse:
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "values": values,
        "error": error,
        "added": added[: service.FRONT_MAX_LENGTH],
        "existing_id": existing_id,
    }
    return render(request, "cards/new.html", context, status)


@router.get("/subjects/{subject_id}/cards/new")
def new_form(request: Request, access: Writable, added: str = "") -> HTMLResponse:
    return _new_page(request, access, {}, added=added)


@router.post("/subjects/{subject_id}/cards/new")
def create(
    request: Request,
    access: Writable,
    db: Db,
    clock: Clk,
    front: Annotated[str, Form()] = "",
    back: Annotated[str, Form()] = "",
    example: Annotated[str, Form()] = "",
    memo: Annotated[str, Form()] = "",
    more: Annotated[str, Form()] = "",
) -> Response:
    values = {"front": front, "back": back, "example": example, "memo": memo}
    try:
        result = service.add_card(db, clock, _sid(access), _uid(access), front, back, example, memo)
    except service.InvalidCard as e:
        return _new_page(request, access, values, ERROR_KEYS[e.field], status=400)
    if not result.created:
        return _new_page(request, access, values, existing_id=result.card_id)
    base = f"/subjects/{_sid(access)}"
    if more:
        return RedirectResponse(
            f"{base}/cards/new?added={quote(service.validate_front(front))}", status_code=303
        )
    return RedirectResponse(f"{base}?tab=cards", status_code=303)


def _find(db: Database, access: SubjectAccess, raw_id: str) -> service.Card:
    card_id = parse_subject_id(raw_id)
    card = service.get_card(db, _sid(access), card_id) if card_id is not None else None
    if card is None:
        raise HTTPException(404)
    return card


def _card_page(
    request: Request,
    access: SubjectAccess,
    db: Database,
    card: service.Card,
    saved: str | None = None,
    error: str | None = None,
    values: dict[str, str] | None = None,
    taken: bool = False,
    status: int = 200,
) -> HTMLResponse:
    tz = str(access.user["timezone"])
    ids = {int(card["created_by"])}  # type: ignore[arg-type]
    if card["filled_by"] is not None:
        ids.add(int(card["filled_by"]))  # type: ignore[arg-type]
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "item": card,
        "names": view.user_names(db, ids),
        "created_day": local_date(str(card["created_at"]), tz),
        "filled_day": local_date(str(card["filled_at"]), tz) if card["filled_at"] else "",
        "can_fill": not access.is_archived and card["back"] == "",
        "saved_key": SAVED_KEYS.get(saved or ""),
        "error": error,
        "values": values or {},
        "taken": taken,
        "text_lang": view.text_lang,
        "long_front": len(str(card["front"])) > view.LONG_FRONT,
    }
    return render(request, "cards/detail.html", context, status)


@router.get("/subjects/{subject_id}/cards/{card_id}")
def detail(
    request: Request, card_id: str, access: Readable, db: Db, saved: str | None = None
) -> HTMLResponse:
    return _card_page(request, access, db, _find(db, access, card_id), saved)


@router.post("/subjects/{subject_id}/cards/{card_id}/fill")
def fill(
    request: Request,
    card_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    back: Annotated[str, Form()] = "",
    example: Annotated[str, Form()] = "",
    memo: Annotated[str, Form()] = "",
) -> Response:
    card = _find(db, access, card_id)
    values = {"back": back, "example": example, "memo": memo}
    try:
        filled = service.fill_card(
            db,
            clock,
            _sid(access),
            int(card["id"]),
            _uid(access),
            back,
            example,
            memo,  # type: ignore[arg-type]
        )
    except service.InvalidCard as e:
        return _card_page(
            request, access, db, card, error=ERROR_KEYS[e.field], values=values, status=400
        )
    except service.CardNotFound:
        raise HTTPException(404) from None
    if filled is None:
        current = _find(db, access, card_id)
        return _card_page(request, access, db, current, values=values, taken=True)
    return RedirectResponse(f"/subjects/{_sid(access)}/cards/{card['id']}?saved=filled", 303)
