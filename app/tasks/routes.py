import logging
from datetime import date, timedelta
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth.service import InvalidName
from app.cards.view import text_lang
from app.core.clock import Clock, local_today
from app.core.db import Database
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.push import notify
from app.subjects.access import (
    SubjectAccess,
    parse_subject_id,
    subject_member,
    writable_subject_member,
)
from app.subjects.service import SubjectNotFound
from app.tasks import (
    card_homework,
    cards,
    comments,
    manage,
    nudges,
    ranges,
    recurrence,
    recurrence_manage,
    reviews,
    service,
    submissions,
)
from app.tasks.nudges import nudged_by
from app.tasks.service import VISIBLE_ASSIGNMENT
from app.tasks.tags import compute_tag, due_phrase, late_days

router = APIRouter()

logger = logging.getLogger(__name__)

Db = Annotated[Database, Depends(get_db)]
Clk = Annotated[Clock, Depends(get_clock)]
Writable = Annotated[SubjectAccess, Depends(writable_subject_member)]
Member = Annotated[SubjectAccess, Depends(subject_member)]

SAVED_KEYS = {
    "created": "tasks.saved.created",
    "submitted": "tasks.saved.submitted",
    "edited": "tasks.saved.edited",
    "nudged": "tasks.saved.nudged",
    "nudged_night": "tasks.saved.nudged_night",
    "nudge_limit": "tasks.saved.nudge_limit",
    "nudge_done": "tasks.saved.nudge_done",
}
# These two carry who was nudged as `-<user id>` after the key.
NUDGE_NAMED = ("nudged", "nudged_night")


def _notify(request: Request, db: Database, clock: Clock, send, *args) -> None:
    """Notify after a saved change; with no key, or on any failure, do nothing."""
    sender = request.app.state.push_sender
    if sender is None:
        return
    try:
        send(db, clock, request.app.state.translator, sender, *args)
    except Exception as exc:
        logger.warning("Notification failed: %s", type(exc).__name__)


def _today(clock: Clock, access: SubjectAccess) -> date:
    return local_today(clock, str(access.user["timezone"]))


def _parse_date(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw) if raw.isascii() and raw else None
    except ValueError:
        return None


def _repeat_context(
    db: Database,
    access: SubjectAccess,
    on: bool,
    days: set[int],
    start: date | None,
    start_text: str,
    end_text: str,
    amount: str,
    suggest: bool,
    initial: str = "",
    end: date | None = None,
) -> dict:
    """What the repeat part of the form shows; the amount is pre-filled when `suggest`.

    `initial` is the amount the form first filled in; it goes back as a hidden value so the
    server can tell whether a person changed the amount.
    """
    suggestion = None
    if start is not None:
        suggestion = recurrence.suggested_amount(
            db,
            int(access.subject["id"]),  # type: ignore[arg-type]
            frozenset(days) or frozenset(range(7)),
            start,
            end,
        )
    if suggest and suggestion is not None:
        amount = initial = str(suggestion[1])
    basis = recurrence.suggestion_basis(db, int(access.subject["id"]))  # type: ignore[arg-type]
    return {
        "initial": initial,
        "remaining": basis[1] if basis else None,
        "target": basis[2].isoformat() if basis else None,
        "on": on,
        "days": days,
        "start": start_text,
        "end": end_text,
        "amount": amount,
        "suggested": suggestion[1] if suggestion else None,
    }


def _new_page(
    request: Request,
    access: SubjectAccess,
    title: str,
    description: str,
    due_date: str,
    db: Database,
    error: str | None = None,
    status: int = 200,
    range_start: str = "",
    range_end: str = "",
    question: str = "",
    repeat: dict | None = None,
) -> HTMLResponse:
    suggestion = ranges.suggested_start(db, int(access.subject["id"]))  # type: ignore[arg-type]
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "title": title,
        "description": description,
        "due_date": due_date,
        "error": error,
        "goal": suggestion[0] if suggestion else None,
        "suggested_start": suggestion[1] if suggestion else None,
        "range_start": range_start,
        "range_end": range_end,
        "question": question,
        "repeat": repeat,
    }
    return render(request, "tasks/new.html", context, status)


@router.get("/subjects/{subject_id}/tasks/new")
def new_form(request: Request, access: Writable, db: Db, clock: Clk) -> HTMLResponse:
    tomorrow = _today(clock, access) + timedelta(days=1)
    repeat = _repeat_context(
        db, access, False, set(range(7)), tomorrow, tomorrow.isoformat(), "", "", True
    )
    return _new_page(request, access, "", "", tomorrow.isoformat(), db, repeat=repeat)


@router.post("/subjects/{subject_id}/tasks/new")
def create(
    request: Request,
    access: Writable,
    db: Db,
    clock: Clk,
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    due_date: Annotated[str, Form()] = "",
    range_start: Annotated[str, Form()] = "",
    range_end: Annotated[str, Form()] = "",
    question: Annotated[str, Form()] = "",
    repeat: Annotated[str | None, Form()] = None,
    weekdays: Annotated[list[str] | None, Form()] = None,
    start_date: Annotated[str, Form()] = "",
    end_date: Annotated[str, Form()] = "",
    per_amount: Annotated[str, Form()] = "",
    per_amount_initial: Annotated[str, Form()] = "",
) -> Response:
    if repeat is not None:
        return _create_repeat(
            request, access, db, clock, title, description, question,
            weekdays or [], start_date, end_date, per_amount, per_amount_initial,
        )  # fmt: skip
    due = _parse_date(due_date)
    try:
        task = service.create_task(
            db,
            clock,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            title,
            description,
            due,
            ranges.parse_number(range_start),
            ranges.parse_number(range_end),
            question,
        )
    except InvalidName:
        key = "tasks.error.title"
    except service.InvalidDescription:
        key = "tasks.error.description"
    except service.InvalidQuestion:
        key = "tasks.error.question"
    except service.InvalidDueDate:
        key = "tasks.error.due"
    except ranges.InvalidRange:
        key = "tasks.error.range"
    except SubjectNotFound:
        raise HTTPException(404) from None
    else:
        _notify(request, db, clock, notify.notify_task_created, task["id"], access.user["id"])
        url = f"/subjects/{access.subject['id']}/tasks/{task['id']}?saved=created"
        return RedirectResponse(url, status_code=303)
    return _new_page(
        request,
        access,
        title,
        description,
        due_date,
        db,
        key,
        400,
        range_start,
        range_end,
        question,
    )


def _create_repeat(
    request: Request,
    access: SubjectAccess,
    db: Database,
    clock: Clock,
    title: str,
    description: str,
    question: str,
    weekdays: list[str],
    start_date: str,
    end_date: str,
    per_amount: str,
    initial: str,
) -> Response:
    try:
        days = set(recurrence.parse_weekdays(weekdays))
    except recurrence.NoWeekdays:
        days = set()
    start, end = _parse_date(start_date), _parse_date(end_date)
    if initial and per_amount == initial and days and start is not None:
        # Untouched since the form filled it in: follow the days and dates actually chosen.
        again = recurrence.suggested_amount(
            db,
            int(access.subject["id"]),
            frozenset(days),
            start,
            end,  # type: ignore[arg-type]
        )
        per_amount = initial = str(again[1]) if again is not None else ""
    try:
        amount = ranges.parse_number(per_amount)
    except ranges.InvalidRange:
        amount = None
        key = "tasks.error.repeat_amount"
    else:
        key = None
    if key is None:
        try:
            if end_date and end is None:
                raise recurrence.InvalidEnd(end_date)
            recurrence.create_recurrence(
                db,
                clock,
                int(access.user["id"]),  # type: ignore[arg-type]
                int(access.subject["id"]),  # type: ignore[arg-type]
                title,
                description,
                question,
                frozenset(days),
                start,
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
        except recurrence.InvalidStart:
            key = "tasks.error.repeat_start"
        except recurrence.InvalidEnd:
            key = "tasks.error.repeat_end"
        except recurrence.InvalidAmount:
            key = "tasks.error.repeat_amount"
        except recurrence.TooManyRecurrences:
            key = "tasks.error.repeat_too_many"
        except SubjectNotFound:
            raise HTTPException(404) from None
        else:
            url = f"/subjects/{access.subject['id']}?saved=recurrence_created"
            return RedirectResponse(url, status_code=303)
    tomorrow = (_today(clock, access) + timedelta(days=1)).isoformat()
    context = _repeat_context(
        db, access, True, days, start, start_date, end_date, per_amount, False, initial, end
    )
    return _new_page(
        request, access, title, description, tomorrow, db, key, 400, question=question,
        repeat=context,
    )  # fmt: skip


def _task_path(access: SubjectAccess, task_id: int) -> str:
    return f"/subjects/{access.subject['id']}/tasks/{task_id}"


def _safe_next(raw: str | None, access: SubjectAccess, task_id: int) -> str:
    """Today or this task's screen; anything else falls back to the task screen."""
    task_path = _task_path(access, task_id)
    return raw if raw in ("/", task_path) else task_path


def _saved_notice(
    saved: str | None, people: list[cards.Person]
) -> tuple[str | None, dict[str, str]]:
    """The notice key for `?saved=`, with the nudged person's name when the key has one."""
    key, _, who = (saved or "").partition("-")
    if key not in SAVED_KEYS:
        return None, {}
    if key not in NUDGE_NAMED:
        return (key, {}) if not who else (None, {})
    person = next((p for p in people if who.isdigit() and p.user_id == int(who)), None)
    return (key, {"name": person.name}) if person else (None, {})


def _due_class(status: str | None, due: date, today: date) -> str:
    """The class of the due text: yellow on the day, red once missed, and only while to do."""
    if status != "todo":
        return ""
    if due < today:
        return "due-missed"
    return "due-today" if due == today else ""


def _detail_page(
    request: Request,
    access: SubjectAccess,
    db: Database,
    clock: Clock,
    task_id: int,
    saved: str | None = None,
    error: str | None = None,
    next_url: str | None = None,
    comment: str = "",
    comment_for: int | None = None,
    form: tuple[str, str] = ("", ""),
    new_comment: str = "",
    comment_error: str | None = None,
    open_comments: bool = False,
    status: int = 200,
    card_form: dict[int, str] | None = None,
    blank: frozenset[int] = frozenset(),
) -> HTMLResponse:
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    viewer_id = int(access.user["id"])  # type: ignore[arg-type]
    tasks = db.execute(
        "SELECT t.*, u.name AS creator_name, q.name AS asker_name, g.unit AS range_unit"
        " FROM tasks t JOIN users u ON u.id = t.created_by"
        " LEFT JOIN users q ON q.id = t.question_by"
        " LEFT JOIN subject_goals g ON g.id = t.goal_id WHERE t.id = ? AND t.subject_id = ?",
        (task_id, subject_id),
    ).rows
    if not tasks:
        raise HTTPException(404)
    task = tasks[0]
    service.ensure_assignments(db, clock, viewer_id, subject_id)
    today = _today(clock, access)
    due = date.fromisoformat(str(task["due_date"]))  # create_task always stores one
    assignments = db.execute(
        "SELECT a.user_id, a.status, a.first_submitted_on, u.name FROM task_assignments a"
        " JOIN tasks t ON t.id = a.task_id JOIN users u ON u.id = a.user_id"
        f" WHERE a.task_id = ? AND {VISIBLE_ASSIGNMENT} ORDER BY a.id",
        (task_id,),
    ).rows
    can_nudge = nudges.nudgeable_user_ids(db, viewer_id, subject_id, task_id)
    nudged = nudges.nudged_today(db, clock, subject_id, can_nudge)
    people = []
    for a in assignments:
        first = a["first_submitted_on"]
        state = str(a["status"])
        people.append(
            cards.Person(
                int(a["user_id"]),  # type: ignore[arg-type]
                str(a["name"]),
                state,
                compute_tag(state, due, today, mine=a["user_id"] == viewer_id),
                late_days(due, date.fromisoformat(str(first))) if first else 0,
                int(a["user_id"]) in can_nudge,  # type: ignore[arg-type]
                nudged.get(int(a["user_id"]), 0) >= nudges.DAILY_LIMIT,  # type: ignore[arg-type]
                nudged.get(int(a["user_id"]), 0),  # type: ignore[arg-type]
                f"{_task_path(access, task_id)}/nudge/{a['user_id']}",
            )
        )
    saved_key, saved_params = _saved_notice(saved, people)
    others = db.execute(
        "SELECT COUNT(*) AS n FROM subject_members WHERE subject_id = ? AND user_id != ?"
        " AND left_at IS NULL",
        (subject_id, viewer_id),
    ).rows[0]["n"]
    me = next((p for p in people if p.user_id == viewer_id), None)
    kind = task["homework_kind"]
    lines = card_homework.task_cards(db, task_id, kind) if kind else []
    others_subs = reviews.others_submissions(db, task_id, viewer_id, str(access.user["timezone"]))
    mine = None
    if me is not None:
        own = submissions.find_assignment(db, task_id, subject_id, viewer_id)
        history = submissions.list_submissions(
            db,
            int(own["id"]),  # type: ignore[arg-type]
            str(access.user["timezone"]),
        )
        if kind:
            card_homework.attach_answers(db, task_id, history)
        previous = {
            int(a["task_card_id"]): str(a["body"])  # type: ignore[arg-type]
            for a in (history[-1]["answers"] if kind and history else [])  # type: ignore[attr-defined]
        }
        sent = history[-1] if history else None
        earlier_note = (
            sent is not None
            and own["status"] == "submitted"
            and not kind
            and not task["question"]
            and bool(sent["body"] or sent["link"])
        )
        edit = earlier_note and form == ("", "")
        mine = {
            "history": history,
            "card_kind": kind,
            "card_lines": lines,
            "card_values": card_form if card_form is not None else previous,
            "card_blank": blank,
            "can_submit": own["status"] in submissions.SUBMITTABLE and not access.is_archived,
            "action": f"{_task_path(access, task_id)}/submit",
            "body": str(sent["body"] or "") if edit else form[0],  # type: ignore[index]
            "link": str(sent["link"] or "") if edit else form[1],  # type: ignore[index]
            "edit_note": earlier_note,
            "body_key": "tasks.submit.body",
            "button_key": "tasks.submit.button",
            "done": False,
            "simple": True,
            "status": own["status"],
            "tag": me.tag,
            "question": task["question"],
            "asker": task["asker_name"] or task["creator_name"],
            "open": bool(form[0] or form[1]),
            "nudger": nudged_by(db, viewer_id, task_id=task_id).get(task_id, ""),
        }
    if kind:
        card_homework.attach_answers(
            db,
            task_id,
            [s for g in others_subs for s in g["submissions"]],
            "submission_id",  # type: ignore[misc]
        )
    path = _task_path(access, task_id)
    target = _safe_next(next_url, access, task_id)
    repeat_days: frozenset[int] = frozenset()
    repeat_edit = repeat_stop = False
    if task["recurrence_id"] is not None:
        rec = recurrence_manage.find_recurrence(db, subject_id, int(task["recurrence_id"]))  # type: ignore[arg-type]
        if rec is not None:
            repeat_days = recurrence.parse_weekdays_text(str(rec["weekdays"]))
            if not access.is_archived:
                try:
                    recurrence_manage.find_stoppable(
                        db,
                        viewer_id,
                        subject_id,
                        int(rec["id"]),  # type: ignore[arg-type]
                    )
                    repeat_stop = True
                except recurrence_manage.RecurrenceNotFound:
                    pass
            if rec["created_by"] == viewer_id and not access.is_archived:
                try:
                    recurrence_manage.find_editable(
                        db,
                        clock,
                        viewer_id,
                        subject_id,
                        int(rec["id"]),  # type: ignore[arg-type]
                    )
                    repeat_edit = True
                except recurrence_manage.RecurrenceNotFound:
                    pass
    all_comments = comments.list_comments(db, task_id, str(access.user["timezone"]))
    shown_comments = all_comments[-comments.SHOWN :]
    due_key, due_params = due_phrase(due, today)
    others_people = [p for p in people if p.user_id != viewer_id]
    context = {
        "due_key": due_key,
        "due_params": due_params,
        "due_class": _due_class(me.status if me else None, due, today),
        "others_total": len(others_people),
        "others_submitted": sum(p.status in ("submitted", "approved") for p in others_people),
        "comments_open": open_comments or bool(comment_error),
        "rest_open": (saved or "").startswith("nudge"),
        "repeat_days": repeat_days,
        "repeat_edit": repeat_edit,
        "repeat_stop": repeat_stop,
        "repeat_id": task["recurrence_id"],
        "nav": "subjects",
        "subject": access.subject,
        "access": access,
        "task": task,
        "card_count": len(lines),
        "text_lang": text_lang,
        "due": due,
        "can_manage": task["created_by"] == viewer_id and not access.is_archived,
        "can_attach": not access.is_archived
        and not manage.has_submissions(db, task_id)
        and manage.can_attach_question(db, viewer_id, subject_id, task),
        "my_tag": me.tag if me else None,
        "my_late_days": me.late_days if me else 0,
        "cards": cards.build(
            people,
            others_subs,
            viewer_id,
            not access.is_archived,
            lambda submission_id, action: f"{path}/submissions/{submission_id}/{action}",
            comment_for,
            comment,
            mine,
            me.status if me else None,
        ),
        "saved": saved_key,
        "saved_keys": SAVED_KEYS,
        "saved_params": saved_params,
        "error": error,
        "no_other_members": not others,
        "next_url": target,
        "comments": shown_comments,
        "comments_total": len(all_comments),
        "comments_folded": all_comments[: -comments.SHOWN],
        "can_comment": not access.is_archived,
        "comments_action": f"{path}/comments",
        "new_comment": new_comment,
        "comment_error": comment_error,
        "comment_max": comments.BODY_MAX_LENGTH,
    }
    return render(request, "tasks/detail.html", context, status)


@router.get("/subjects/{subject_id}/tasks/{task_id}")
def detail(
    request: Request,
    task_id: str,
    access: Member,
    db: Db,
    clock: Clk,
    saved: str | None = None,
    next: str | None = None,
    open: str | None = None,
) -> HTMLResponse:
    parsed = parse_subject_id(task_id)
    if parsed is None:
        raise HTTPException(404)
    return _detail_page(
        request, access, db, clock, parsed, saved, next_url=next, open_comments=open == "comments"
    )


def _review(
    request: Request,
    action: str,
    task_id: str,
    submission_id: str,
    access: SubjectAccess,
    db: Database,
    clock: Clock,
    comment: str,
    next_url: str,
) -> Response:
    task = parse_subject_id(task_id)
    submission = parse_subject_id(submission_id)
    if task is None or submission is None:
        raise HTTPException(404)
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    viewer_id = int(access.user["id"])  # type: ignore[arg-type]
    found = reviews.find_submission(db, subject_id, task, submission)
    if found is None or found["user_id"] == viewer_id:
        raise HTTPException(404)
    target = _safe_next(next_url, access, task)
    page = partial(_detail_page, request, access, db, clock, task, next_url=target, comment=comment)
    page_400 = partial(page, comment_for=submission)
    try:
        reviews.review(db, clock, viewer_id, subject_id, task, submission, action, comment)
    except reviews.InvalidComment:
        key = "tasks.review.error_reason" if action == "redo" else "tasks.review.error_comment"
        return page_400(error=key, status=400)
    except reviews.Stale:
        return page(error="tasks.review.stale", comment="", status=409)
    _notify(
        request,
        db,
        clock,
        notify.notify_reviewed,
        task,
        found["user_id"],
        viewer_id,
        action == "redo",
    )
    return RedirectResponse(target, status_code=303)


@router.post("/subjects/{subject_id}/tasks/{task_id}/submissions/{submission_id}/approve")
def approve(
    request: Request,
    task_id: str,
    submission_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    comment: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "",
) -> Response:
    return _review(request, "approve", task_id, submission_id, access, db, clock, comment, next)


@router.post("/subjects/{subject_id}/tasks/{task_id}/submissions/{submission_id}/redo")
def redo(
    request: Request,
    task_id: str,
    submission_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    comment: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "",
) -> Response:
    return _review(request, "redo", task_id, submission_id, access, db, clock, comment, next)


async def _answer_fields(request: Request) -> dict[str, str]:
    form = await request.form()
    return {
        k: v
        for k, v in form.items()
        if k.startswith(card_homework.ANSWER_PREFIX) and isinstance(v, str)
    }


@router.post("/subjects/{subject_id}/tasks/{task_id}/submit")
def submit(
    request: Request,
    task_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    card_raw: Annotated[dict[str, str], Depends(_answer_fields)],
    body: Annotated[str, Form()] = "",
    link: Annotated[str, Form()] = "",
) -> Response:
    parsed = parse_subject_id(task_id)
    if parsed is None:
        raise HTTPException(404)
    kind = db.execute(
        "SELECT homework_kind FROM tasks WHERE id = ? AND subject_id = ?",
        (parsed, int(access.subject["id"])),  # type: ignore[arg-type]
    ).rows
    answers = None
    card_form: dict[int, str] | None = None
    blank: frozenset[int] = frozenset()
    key = ""
    if kind and kind[0]["homework_kind"]:
        try:
            own = submissions.find_assignment(
                db,
                parsed,
                int(access.subject["id"]),  # type: ignore[arg-type]
                int(access.user["id"]),  # type: ignore[arg-type]
            )
        except submissions.NotAssigned:
            raise HTTPException(404) from None
        if own["status"] not in submissions.SUBMITTABLE:
            raise HTTPException(409)
        card_form = {}
        for name, value in card_raw.items():
            suffix = name.removeprefix(card_homework.ANSWER_PREFIX)
            if not suffix.isascii() or not suffix.isdigit():
                raise HTTPException(404)
            card_form[int(suffix)] = value
        try:
            answers = card_homework.check_answers(
                db, parsed, str(kind[0]["homework_kind"]), card_form
            )
        except card_homework.UnknownCard:
            raise HTTPException(404) from None
        except card_homework.InvalidAnswers as e:
            key = "tasks.error.card_answers"
            blank = frozenset(e.blank)
    if not key:
        try:
            submissions.submit(
                db,
                clock,
                int(access.user["id"]),  # type: ignore[arg-type]
                int(access.subject["id"]),  # type: ignore[arg-type]
                parsed,
                body,
                link,
                answers,
            )
        except submissions.NotAssigned:
            raise HTTPException(404) from None
        except submissions.NotSubmittable:
            raise HTTPException(409) from None
        except submissions.AnswerRequired:
            key = "tasks.error.answer"
        except submissions.InvalidBody:
            key = "tasks.error.body"
        except submissions.InvalidLink:
            key = "tasks.error.link"
        else:
            _notify(request, db, clock, notify.notify_submitted, parsed, access.user["id"])
            url = f"/subjects/{access.subject['id']}/tasks/{parsed}?saved=submitted"
            return RedirectResponse(url, status_code=303)
    return _detail_page(
        request,
        access,
        db,
        clock,
        parsed,
        error=key,
        form=(body, link),
        status=400,
        card_form=card_form,
        blank=blank,
    )


@router.post("/subjects/{subject_id}/tasks/{task_id}/nudge/{user_id}")
def nudge(
    request: Request, task_id: str, user_id: str, access: Member, db: Db, clock: Clk
) -> Response:
    task = parse_subject_id(task_id)
    recipient = parse_subject_id(user_id)
    if task is None or recipient is None:
        raise HTTPException(404)
    sender_id = int(access.user["id"])  # type: ignore[arg-type]
    result = nudges.nudge(db, clock, sender_id, int(access.subject["id"]), task, recipient)  # type: ignore[arg-type]
    if result.result is nudges.NudgeResult.NOT_FOUND:
        raise HTTPException(404)
    saved = {
        nudges.NudgeResult.LIMIT: "nudge_limit",
        nudges.NudgeResult.ALREADY_SUBMITTED: "nudge_done",
    }.get(result.result)
    if saved is None:
        _notify(request, db, clock, notify.notify_nudged, task, recipient, sender_id)
        zone = db.execute("SELECT timezone FROM users WHERE id = ?", (recipient,)).rows[0]
        night = notify.is_night(clock, str(zone["timezone"]))
        saved = f"{'nudged_night' if night else 'nudged'}-{recipient}"
    return RedirectResponse(f"{_task_path(access, task)}?saved={saved}", status_code=303)


def _comments_url(access: SubjectAccess, task_id: int) -> str:
    return f"{_task_path(access, task_id)}?open=comments#comments"


@router.post("/subjects/{subject_id}/tasks/{task_id}/comments")
def add_comment(
    request: Request,
    task_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    body: Annotated[str, Form()] = "",
) -> Response:
    parsed = parse_subject_id(task_id)
    if parsed is None:
        raise HTTPException(404)
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    try:
        saved = comments.add_comment(
            db,
            clock,
            int(access.user["id"]),
            subject_id,
            parsed,
            body,  # type: ignore[arg-type]
        )
    except comments.InvalidComment:
        return _detail_page(
            request, access, db, clock, parsed, new_comment=body,
            comment_error="tasks.comments.error", status=400,
        )  # fmt: skip
    if saved is None:
        raise HTTPException(404)
    _notify(request, db, clock, notify.notify_commented, parsed, saved)
    return RedirectResponse(_comments_url(access, parsed), status_code=303)


@router.post("/subjects/{subject_id}/tasks/{task_id}/comments/{comment_id}/delete")
def delete_comment(task_id: str, comment_id: str, access: Writable, db: Db) -> Response:
    parsed = parse_subject_id(task_id)
    comment = parse_subject_id(comment_id)
    if parsed is None or comment is None:
        raise HTTPException(404)
    if not comments.task_in_subject(db, int(access.subject["id"]), parsed):  # type: ignore[arg-type]
        raise HTTPException(404)
    found = comments.owner_of(db, comment)
    if found is not None:
        owner, on_task = found
        if owner != access.user["id"] or on_task != parsed:
            raise HTTPException(404)
        comments.delete_comment(db, comment)
    return RedirectResponse(_comments_url(access, parsed), status_code=303)


def _own_task(db: Database, access: SubjectAccess, task_id: str) -> tuple[int, dict]:
    parsed = parse_subject_id(task_id)
    if parsed is None:
        raise HTTPException(404)
    try:
        task = manage.find_own_task(
            db,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            parsed,
        )
    except manage.TaskNotFound:
        raise HTTPException(404) from None
    return parsed, task


def _edit_page(
    request: Request,
    access: SubjectAccess,
    task: dict,
    title: str,
    description: str,
    due_date: str,
    locked: bool,
    db: Database,
    error: str | None = None,
    status: int = 200,
    range_values: tuple[str, str] | None = None,
    question: str | None = None,
) -> HTMLResponse:
    can_delete = not manage.has_submissions(db, int(task["id"]))
    asker = None
    if task["question_by"]:
        asker = str(
            db.execute("SELECT name FROM users WHERE id = ?", (task["question_by"],)).rows[0][
                "name"
            ]
        )
    goal = None
    if task["goal_id"] is not None and can_delete:
        rows = db.execute("SELECT * FROM subject_goals WHERE id = ?", (task["goal_id"],)).rows
        goal = rows[0] if rows and rows[0]["total"] else None
    suggested = task["range_start"] or (
        ranges.next_start(db, int(task["goal_id"])) if goal is not None else None
    )
    shown = range_values or (str(task["range_start"] or ""), str(task["range_end"] or ""))
    context = {
        "goal": goal,
        "suggested_start": suggested,
        "range_start": shown[0],
        "range_end": shown[1],
        "nav": "subjects",
        "subject": access.subject,
        "task": task,
        "title": title,
        "description": description,
        "due_date": due_date,
        "locked": locked,
        "error": error,
        "can_delete": can_delete,
        "question": (task["question"] or "")
        if question is None or not can_delete or manage.question_is_helpers(task)
        else question,
        "question_locked": not can_delete,
        "question_by_helper": manage.question_is_helpers(task),
        "asker": asker,
    }
    return render(request, "tasks/edit.html", context, status)


@router.get("/subjects/{subject_id}/tasks/{task_id}/edit")
def edit_form(request: Request, task_id: str, access: Writable, db: Db, clock: Clk) -> HTMLResponse:
    _, task = _own_task(db, access, task_id)
    locked = manage.due_is_locked(task, _today(clock, access))
    return _edit_page(
        request,
        access,
        task,
        str(task["title"]),
        str(task["description"]),
        str(task["due_date"]),
        locked,
        db,
    )


@router.post("/subjects/{subject_id}/tasks/{task_id}/edit")
def edit(
    request: Request,
    task_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    due_date: Annotated[str, Form()] = "",
    range_fields: Annotated[str | None, Form()] = None,
    range_start: Annotated[str, Form()] = "",
    range_end: Annotated[str, Form()] = "",
    question_field: Annotated[str | None, Form()] = None,
    question: Annotated[str, Form()] = "",
) -> Response:
    parsed, task = _own_task(db, access, task_id)
    locked = manage.due_is_locked(task, _today(clock, access))
    try:
        due = date.fromisoformat(due_date) if due_date.isascii() and due_date else None
    except ValueError:
        due = None
    try:
        manage.update_task(
            db,
            clock,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            parsed,
            title,
            description,
            due,
            range_fields is not None,
            ranges.parse_number(range_start),
            ranges.parse_number(range_end),
            question,
            question_field is not None,
        )
    except InvalidName:
        key = "tasks.error.title"
    except service.InvalidDescription:
        key = "tasks.error.description"
    except service.InvalidQuestion:
        key = "tasks.error.question"
    except manage.QuestionLocked:
        key = "tasks.error.question_locked"
    except service.InvalidDueDate:
        key = "tasks.error.due"
    except manage.DueDateLocked:
        key = "tasks.error.due_locked"
    except ranges.InvalidRange:
        key = "tasks.error.range"
    except ranges.RangeLocked:
        key = "tasks.error.range_locked"
    except manage.TaskNotFound:
        raise HTTPException(404) from None
    else:
        url = f"/subjects/{access.subject['id']}/tasks/{parsed}?saved=edited"
        return RedirectResponse(url, status_code=303)
    shown_due = str(task["due_date"]) if locked else due_date
    values = (range_start, range_end)
    return _edit_page(
        request, access, task, title, description, shown_due, locked, db, key, 400, values, question
    )


def _question_page(
    request: Request,
    access: SubjectAccess,
    task: dict,
    question: str,
    error: str | None = None,
    status: int = 200,
    locked: bool = False,
) -> HTMLResponse:
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "task": task,
        "question": question,
        "error": error,
        "locked": locked,
        "due": date.fromisoformat(str(task["due_date"])),
    }
    return render(request, "tasks/question.html", context, status)


def _helper_task(db: Database, access: SubjectAccess, task_id: str) -> tuple[int, dict]:
    parsed = parse_subject_id(task_id)
    if parsed is None:
        raise HTTPException(404)
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    task = manage.find_task(db, subject_id, parsed)
    if task is None or not manage.can_attach_question(
        db,
        int(access.user["id"]),  # type: ignore[arg-type]
        subject_id,
        task,
    ):
        raise HTTPException(404)
    return parsed, task


@router.get("/subjects/{subject_id}/tasks/{task_id}/question")
def question_form(request: Request, task_id: str, access: Writable, db: Db) -> HTMLResponse:
    _, task = _helper_task(db, access, task_id)
    if manage.has_submissions(db, int(task["id"])):
        return _question_page(
            request, access, task, str(task["question"] or ""), None, 409, locked=True
        )
    return _question_page(request, access, task, str(task["question"] or ""))


@router.post("/subjects/{subject_id}/tasks/{task_id}/question")
def question_save(
    request: Request,
    task_id: str,
    access: Writable,
    db: Db,
    clock: Clk,
    question: Annotated[str, Form()] = "",
) -> Response:
    parsed, task = _helper_task(db, access, task_id)
    try:
        manage.attach_question(
            db,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            parsed,
            question,
        )
    except manage.TaskNotFound:
        raise HTTPException(404) from None
    except service.InvalidQuestion:
        return _question_page(request, access, task, question, "tasks.error.question", 400)
    except manage.QuestionLocked:
        return _question_page(
            request, access, task, str(task["question"] or ""), None, 409, locked=True
        )
    clean = service.normalize_question(question)
    if clean is not None and clean != task["question"]:
        _notify(request, db, clock, notify.notify_task_question, parsed, access.user["id"])
    return RedirectResponse(
        f"/subjects/{access.subject['id']}/tasks/{parsed}?saved=edited", status_code=303
    )


@router.get("/subjects/{subject_id}/tasks/{task_id}/delete")
def delete_form(request: Request, task_id: str, access: Writable, db: Db) -> HTMLResponse:
    parsed, task = _own_task(db, access, task_id)
    context = {
        "nav": "subjects",
        "subject": access.subject,
        "task": task,
        "error": None,
        "blocked": manage.has_submissions(db, parsed),
        "comment_count": comments.count_comments(db, parsed),
    }
    return render(request, "tasks/delete.html", context)


@router.post("/subjects/{subject_id}/tasks/{task_id}/delete")
def delete(request: Request, task_id: str, access: Writable, db: Db) -> Response:
    parsed, task = _own_task(db, access, task_id)
    try:
        manage.delete_task(
            db,
            int(access.user["id"]),  # type: ignore[arg-type]
            int(access.subject["id"]),  # type: ignore[arg-type]
            parsed,
        )
    except manage.TaskNotFound:
        raise HTTPException(404) from None
    except manage.HasSubmissions:
        context = {
            "nav": "subjects",
            "subject": access.subject,
            "task": task,
            "error": "tasks.error.has_submissions",
            "blocked": True,
        }
        return render(request, "tasks/delete.html", context, 409)
    return RedirectResponse(f"/subjects/{access.subject['id']}?saved=task_deleted", status_code=303)
