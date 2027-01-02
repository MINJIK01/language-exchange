import logging
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.cards import service, view
from app.core.clock import Clock
from app.core.db import Database
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.push import notify
from app.subjects.access import SubjectAccess, parse_subject_id, subject_member
from app.tasks.times import local_date

logger = logging.getLogger(__name__)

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
SAVED_KEYS = {"filled": "cards.saved.filled", "edited": "cards.saved.edited"}


def _notify(request: Request, db: Database, clock: Clock, send, *args) -> None:
    """Notify after a saved change; with no key, or on any failure, do nothing."""
    sender = request.app.state.push_sender
    if sender is None:
        return
    try:
        send(db, clock, request.app.state.translator, sender, *args)
    except Exception as exc:
        logger.warning("Notification failed: %s", type(exc).__name__)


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


def editable_card_subject(
    access: Annotated[SubjectAccess, Depends(card_subject)],
) -> SubjectAccess:
    """Editing and deleting are not possible in an archived subject: 404, not 409."""
    if access.is_archived:
        raise HTTPException(404)
    return access


Readable = Annotated[SubjectAccess, Depends(card_subject)]
Editable = Annotated[SubjectAccess, Depends(editable_card_subject)]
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
    if result.created and not service.validate_back(back):
        _notify(request, db, clock, notify.notify_card_asked, result.card_id, _uid(access))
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


def _can_edit(access: SubjectAccess, card: service.Card) -> tuple[bool, bool]:
    """(front side, back side) the viewer may edit; the back only once it is filled."""
    kind, role, me = str(access.subject["kind"]), str(access.member["role"]), _uid(access)
    return (
        service.can_edit_front(kind, role, me, card),
        card["back"] != "" and service.can_edit_back(kind, role, me, card),
    )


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
    open_sentences: bool = False,
) -> HTMLResponse:
    tz = str(access.user["timezone"])
    ids = {int(card["created_by"])}  # type: ignore[arg-type]
    if card["filled_by"] is not None:
        ids.add(int(card["filled_by"]))  # type: ignore[arg-type]
    can_delete = service.can_delete(
        _uid(access),
        card,
        int(access.subject["created_by"]),  # type: ignore[arg-type]
    )
    shown, sentence_total = view.sentences(db, _sid(access), int(card["id"]), tz)  # type: ignore[arg-type]
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "item": card,
        "sentences": shown,
        "sentence_total": sentence_total,
        "open_sentences": open_sentences,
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
        "can_edit": not access.is_archived and (any(_can_edit(access, card)) or can_delete),
    }
    return render(request, "cards/detail.html", context, status)


@router.get("/subjects/{subject_id}/cards/{card_id}")
def detail(
    request: Request,
    card_id: str,
    access: Readable,
    db: Db,
    saved: str | None = None,
    sentences: str = "",
) -> HTMLResponse:
    card = _find(db, access, card_id)
    return _card_page(request, access, db, card, saved, open_sentences=sentences == "all")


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
    if card["created_by"] != _uid(access):
        _notify(request, db, clock, notify.notify_card_explained, int(card["id"]), _uid(access))  # type: ignore[arg-type]
    return RedirectResponse(f"/subjects/{_sid(access)}/cards/{card['id']}?saved=filled", 303)


def _edit_page(
    request: Request,
    access: SubjectAccess,
    card: service.Card,
    sides: tuple[bool, bool],
    values: dict[str, str],
    error: str | None = None,
    existing_id: int | None = None,
    status: int = 200,
) -> HTMLResponse:
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "item": card,
        "edit_front": sides[0],
        "edit_back": sides[1],
        "values": values,
        "error": error,
        "existing_id": existing_id,
        "can_delete": service.can_delete(_uid(access), card, int(access.subject["created_by"])),  # type: ignore[arg-type]
    }
    return render(request, "cards/edit.html", context, status)


def _editable(db: Database, access: SubjectAccess, raw_id: str, for_save: bool = False):
    card = _find(db, access, raw_id)
    sides = _can_edit(access, card)
    deletable = service.can_delete(_uid(access), card, int(access.subject["created_by"]))  # type: ignore[arg-type]
    if not any(sides) and (for_save or not deletable):
        raise HTTPException(404)
    return card, sides


@router.get("/subjects/{subject_id}/cards/{card_id}/edit")
def edit_form(request: Request, card_id: str, access: Editable, db: Db) -> HTMLResponse:
    card, sides = _editable(db, access, card_id)
    values = {k: str(card[k]) for k in ("front", "back", "example", "memo")}
    values["reading"] = service.edit_reading(card, service.subject_reading(db, _sid(access)))
    return _edit_page(request, access, card, sides, values)


@router.post("/subjects/{subject_id}/cards/{card_id}/edit")
def edit(
    request: Request,
    card_id: str,
    access: Editable,
    db: Db,
    clock: Clk,
    front: Annotated[str, Form()] = "",
    reading: Annotated[str, Form()] = "",
    back: Annotated[str, Form()] = "",
    example: Annotated[str, Form()] = "",
    memo: Annotated[str, Form()] = "",
) -> Response:
    card, sides = _editable(db, access, card_id, for_save=True)
    values = {"front": front, "reading": reading, "back": back, "example": example, "memo": memo}
    try:
        result = service.edit_card(
            db,
            clock,
            _sid(access),
            int(card["id"]),  # type: ignore[arg-type]
            _uid(access),
            str(access.subject["kind"]),
            str(access.member["role"]),
            front,
            reading,
            back,
            example,
            memo,
        )
    except service.InvalidCard as e:
        return _edit_page(request, access, card, sides, values, ERROR_KEYS[e.field], status=400)
    except (service.NotAllowed, service.CardNotFound):
        raise HTTPException(404) from None
    if not result.created:
        return _edit_page(request, access, card, sides, values, existing_id=result.card_id)
    return RedirectResponse(f"/subjects/{_sid(access)}/cards/{card['id']}?saved=edited", 303)


def _deletable(db: Database, access: SubjectAccess, raw_id: str) -> service.Card:
    card = _find(db, access, raw_id)
    if not service.can_delete(_uid(access), card, int(access.subject["created_by"])):  # type: ignore[arg-type]
        raise HTTPException(404)
    return card


@router.get("/subjects/{subject_id}/cards/{card_id}/delete")
def delete_form(request: Request, card_id: str, access: Editable, db: Db) -> HTMLResponse:
    card = _deletable(db, access, card_id)
    return render(
        request, "cards/delete.html", {"nav": "subjects", "subject": access.subject, "item": card}
    )


@router.post("/subjects/{subject_id}/cards/{card_id}/delete")
def delete(card_id: str, access: Editable, db: Db) -> Response:
    card = _deletable(db, access, card_id)
    try:
        service.delete_card(db, _sid(access), int(card["id"]))  # type: ignore[arg-type]
    except service.CardNotFound:
        raise HTTPException(404) from None
    return RedirectResponse(f"/subjects/{_sid(access)}?tab=cards&saved=card_deleted", 303)
