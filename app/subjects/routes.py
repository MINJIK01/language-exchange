from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth.service import InvalidName
from app.auth.session import current_user
from app.cards import service as card_service
from app.cards import view as card_view
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.goals import card as goal_card
from app.goals import service as goal_service
from app.goals.queries import member_progress
from app.subjects import board, members, service
from app.subjects.access import (
    SubjectAccess,
    subject_creator,
    subject_member,
    writable_subject_creator,
)
from app.subjects.invite_view import invite_rows
from app.subjects.overview import list_user_subjects, subject_counts
from app.tasks import recurrence
from app.tasks import service as task_service
from app.tasks.tags import Tag
from app.tasks.times import local_date

router = APIRouter()

SAVED = (
    "created",
    "task_deleted",
    "card_deleted",
    "recurrence_created",
    "recurrence_edited",
    "recurrence_stopped",
)
MANAGE_SAVED = {
    "rename": "subjects.saved.rename",
    "member_added": "subjects.saved.member_added",
    "member_removed": "subjects.saved.member_removed",
    "invite_revoked": "subjects.saved.invite_revoked",
    "goal_edit": "goals.saved.edit",
    "goal_new": "goals.saved.new",
    "archived": "subjects.saved.archived",
    "unarchived": "subjects.saved.unarchived",
    "cards": "subjects.saved.cards",
}
KIND_KEYS = {
    "learn": "subjects.kind.learn",
    "solo": "subjects.kind.solo",
    "together": "subjects.kind.together",
}
SAVED_KEYS = {
    "created": "subjects.saved.created",
    "task_deleted": "subjects.saved.task_deleted",
    "card_deleted": "subjects.saved.card_deleted",
    "recurrence_created": "subjects.saved.recurrence_created",
    "recurrence_edited": "subjects.saved.recurrence_edited",
    "recurrence_stopped": "subjects.saved.recurrence_stopped",
}

READING_KEYS = {
    "pinyin": "subjects.cards.reading_pinyin",
    "romaja": "subjects.cards.reading_romaja",
}

User = Annotated[dict[str, Value], Depends(current_user)]


def role_label_key(kind: str, role: str) -> str:
    """The message key for how a role is shown: teacher/supervisor/learner by kind."""
    if role == "helper":
        return "subjects.role.supervisor" if kind == "solo" else "subjects.role.teacher"
    return "subjects.role.learner"


def role_text(t: Callable[..., str], kind: str, role: str) -> str:
    """'배우기 · 학생' style role display; together subjects show no role."""
    if kind == "together":
        return ""
    return t(
        "subjects.role.line",
        kind=t(KIND_KEYS[kind]),
        role=t(role_label_key(kind, role)),
    )


def _count_tag(now: int, review: int) -> Tag | None:
    """'지금 할 것 2' first, then '확인해 줄 것 1', else no tag."""
    if now:
        return Tag("tag-yellow", "clock", "subjects.tag.now", {"count": now})
    if review:
        return Tag("tag-blue", "check", "subjects.tag.review", {"count": review})
    return None


def _list_page(
    request: Request, user: dict[str, Value], db: Database, clock: Clock
) -> HTMLResponse:
    uid = int(user["id"])  # type: ignore[arg-type]
    counts = subject_counts(db, uid, local_today(clock, str(user["timezone"])))
    rows = [
        {
            **row,
            "role_key": role_label_key(str(row["kind"]), str(row["role"])),
            "tag": _count_tag(*counts.get(int(row["id"]), (0, 0))),  # type: ignore[arg-type]
        }
        for row in list_user_subjects(db, uid)
    ]
    context = {
        "nav": "subjects",
        "kind_keys": KIND_KEYS,
        "saved_keys": SAVED_KEYS,
        "user": user,
        "active": [r for r in rows if r["archived_at"] is None],
        "archived": [r for r in rows if r["archived_at"] is not None],
    }
    return render(request, "subjects/list.html", context)


def _new_page(
    request: Request,
    error: str | None = None,
    name: str = "",
    kind: str = "learn",
    role: str = "learner",
    status: int = 200,
    goal: dict[str, str] | None = None,
    cards: bool = False,
) -> HTMLResponse:
    context = {
        "cards": cards,
        "goal": goal or {"text": "", "date": "", "total": "", "unit": ""},
        "nav": "subjects",
        "kind_keys": KIND_KEYS,
        "saved_keys": SAVED_KEYS,
        "error": error,
        "name": name,
        "kind": kind,
        "role": role,
        "kinds": service.KINDS,
    }
    return render(request, "subjects/new.html", context, status_code=status)


def _people(access: SubjectAccess, db: Database) -> list[dict[str, Value]]:
    kind = str(access.subject["kind"])
    return [
        {**m, "role_key": role_label_key(kind, str(m["role"]))}
        for m in members.list_members(db, int(access.subject["id"]))  # type: ignore[arg-type]
    ]


def _detail_page(
    request: Request,
    access: SubjectAccess,
    db: Database,
    clock: Clock,
    saved: str | None = None,
    tab: str = "tasks",
    page: str = "1",
    more: str = "",
) -> HTMLResponse:
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    if not access.is_archived:
        recurrence.materialize(db, clock, access.user, [subject_id])
    if access.member["role"] == "learner" and not access.is_archived:
        task_service.ensure_assignments(db, clock, int(access.user["id"]), subject_id)  # type: ignore[arg-type]
    today = local_today(clock, str(access.user["timezone"]))
    people = _people(access, db)
    task_board = board.build_board(db, access, today, board.parse_page(page), more == "1")
    me = int(access.user["id"])  # type: ignore[arg-type]
    members_tab = tab == "members"
    cards_tab = tab == "cards" and bool(access.subject["cards_enabled"])
    card = None
    progress: dict = {}
    bar_unit = ""
    if members_tab:
        goal = goal_service.current_goal(db, subject_id)
        if goal is not None and goal["total"]:
            progress = member_progress(db, subject_id)
            bar_unit = str(goal["unit"] or "")
    elif not cards_tab:
        card = goal_card.build_card(
            db,
            subject_id,
            me,
            str(access.member["role"]),
            {int(m["user_id"]): str(m["name"]) for m in people},  # type: ignore[arg-type]
            today,
            access.is_archived,
        )
    context = {
        "nav": "subjects",
        "kind_keys": KIND_KEYS,
        "saved_keys": SAVED_KEYS,
        "access": access,
        "subject": access.subject,
        "user": access.user,
        "members": people,
        "tab": "members" if members_tab else "cards" if cards_tab else "tasks",
        "cards_on": bool(access.subject["cards_enabled"]),
        "card_total": card_service.card_count(db, subject_id)
        if access.subject["cards_enabled"]
        else 0,
        **(card_view.tab_context(db, access, board.parse_page(page)) if cards_tab else {}),
        "board": task_board,
        "goal_card": card,
        "progress": progress,
        "bar_unit": bar_unit,
        "row_tag": board.row_tag,
        "my_role_key": role_label_key(str(access.subject["kind"]), str(access.member["role"])),
        "saved": saved,
    }
    return render(request, "subjects/detail.html", context)


def _manage_page(
    request: Request,
    access: SubjectAccess,
    db: Database,
    error: str | None = None,
    name: str | None = None,
    status: int = 200,
    new_invite_url: str | None = None,
    saved: str | None = None,
) -> HTMLResponse:
    kind = str(access.subject["kind"])
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    manageable = not access.is_archived
    people = _people(access, db) if manageable else []
    context = {
        "nav": "subjects",
        "candidates": (
            members.list_candidates(db, subject_id, int(access.user["id"]))  # type: ignore[arg-type]
            if manageable
            else []
        ),
        "removable": [m for m in people if m["user_id"] != access.user["id"]],
        "invites": [
            {**row, "role_key": role_label_key(kind, str(row["role"]))}
            for row in (invite_rows(request, access, db) if manageable else [])
        ],
        "new_invite_url": new_invite_url,
        "access": access,
        "subject": access.subject,
        "user": access.user,
        "saved_key": MANAGE_SAVED.get(saved or ""),
        "current_goal": goal_service.current_goal(db, subject_id),
        "past_goals": [
            {**g, "ended_date": local_date(str(g["ended_at"]), str(access.user["timezone"]))}
            for g in goal_service.past_goals(db, subject_id)
        ],
        "error": error,
        "name": access.subject["name"] if name is None else name,
        "card_count": card_service.card_count(db, subject_id),
        "readings": READING_KEYS,
    }
    return render(request, "subjects/manage.html", context, status_code=status)


@router.get("/subjects")
def subject_list(
    request: Request,
    user: User,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> HTMLResponse:
    return _list_page(request, user, db, clock)


@router.get("/subjects/new")
def new_form(request: Request, user: User) -> HTMLResponse:
    return _new_page(request)


@router.post("/subjects/new")
def create(
    request: Request,
    user: User,
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    name: Annotated[str, Form()] = "",
    kind: Annotated[str, Form()] = "",
    role: Annotated[str, Form()] = "",
    goal_text: Annotated[str, Form()] = "",
    goal_date: Annotated[str, Form()] = "",
    goal_total: Annotated[str, Form()] = "",
    goal_unit: Annotated[str, Form()] = "",
    cards: Annotated[str, Form()] = "",
) -> Response:
    shown_goal = {"text": goal_text, "date": goal_date, "total": goal_total, "unit": goal_unit}
    shown_kind = kind if kind in service.KINDS else "learn"
    shown_role = role if role in service.ROLES else "learner"
    try:
        goal = (
            None
            if goal_service.blank(goal_text, goal_date, goal_total, goal_unit)
            else goal_service.validate_goal(goal_text, goal_date, goal_total, goal_unit)
        )
        subject = service.create_subject(
            db,
            clock,
            int(user["id"]),  # type: ignore[arg-type]
            name,
            kind,
            role or None,
            goal,
            cards_enabled=cards == "1",
        )
    except InvalidName:
        key = "subjects.name.invalid"
    except service.InvalidKind:
        key = "subjects.kind.invalid"
    except service.InvalidRole:
        key = "subjects.role.invalid"
    except goal_service.GoalError as e:
        key = e.key
    else:
        return RedirectResponse(f"/subjects/{subject['id']}?saved=created", status_code=303)
    return _new_page(request, key, name, shown_kind, shown_role, 400, shown_goal, cards == "1")


@router.get("/subjects/{subject_id}")
def detail(
    request: Request,
    access: Annotated[SubjectAccess, Depends(subject_member)],
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    saved: str | None = None,
    tab: str = "tasks",
    page: str = "1",
    more: str = "",
) -> HTMLResponse:
    shown_saved = saved if saved in SAVED else None
    return _detail_page(request, access, db, clock, shown_saved, tab, page, more)


@router.get("/subjects/{subject_id}/manage")
def manage(
    request: Request,
    access: Annotated[SubjectAccess, Depends(subject_creator)],
    db: Annotated[Database, Depends(get_db)],
    saved: str | None = None,
) -> HTMLResponse:
    return _manage_page(request, access, db, saved=saved)


@router.post("/subjects/{subject_id}/rename")
def rename(
    request: Request,
    access: Annotated[SubjectAccess, Depends(writable_subject_creator)],
    db: Annotated[Database, Depends(get_db)],
    name: Annotated[str, Form()] = "",
) -> Response:
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    try:
        service.rename_subject(db, subject_id, name)
    except InvalidName:
        return _manage_page(request, access, db, "subjects.name.invalid", name=name, status=400)
    except service.SubjectArchived:
        raise HTTPException(409) from None
    except service.SubjectNotFound:
        raise HTTPException(404) from None
    return RedirectResponse(f"/subjects/{subject_id}/manage?saved=rename", status_code=303)


@router.post("/subjects/{subject_id}/cards/settings")
def card_settings(
    access: Annotated[SubjectAccess, Depends(writable_subject_creator)],
    db: Annotated[Database, Depends(get_db)],
    enabled: Annotated[str, Form()] = "",
    reading: Annotated[str, Form()] = "",
) -> Response:
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    try:
        service.set_cards(db, subject_id, enabled == "1", reading or None)
    except service.InvalidReading:
        raise HTTPException(400) from None
    except service.SubjectArchived:
        raise HTTPException(409) from None
    except service.SubjectNotFound:
        raise HTTPException(404) from None
    return RedirectResponse(f"/subjects/{subject_id}/manage?saved=cards", status_code=303)
