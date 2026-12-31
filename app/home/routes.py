from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.auth.session import current_user
from app.cards.service import cards_to_explain_today
from app.cards.view import text_lang
from app.core.clock import Clock, local_today
from app.core.config import Settings
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db, get_settings
from app.core.templating import render
from app.goals.achievements import pending_for_review
from app.home.week import week_counts
from app.push.card import push_card
from app.subjects.overview import list_user_subjects
from app.tasks import buckets
from app.tasks.list_routes import rows_of
from app.tasks.queries import load_items
from app.tasks.recurrence import materialize
from app.tasks.service import ensure_assignments
from app.tasks.tags import Tag

router = APIRouter()

NAMES_SHOWN = 3


def achievement_rows(db: Database, user_id: int) -> list[dict[str, Value | Tag]]:
    """One row per goal with achievements waiting for the user, in the task-row shape."""
    groups: dict[int, list[dict[str, Value]]] = {}
    for r in pending_for_review(db, user_id):
        groups.setdefault(int(r["goal_id"]), []).append(r)  # type: ignore[arg-type]
    rows: list[dict[str, Value | Tag]] = []
    for group in groups.values():
        first = group[0]
        rows.append(
            {
                "href": f"/subjects/{first['subject_id']}/goals/{first['goal_id']}/achievement",
                "title": first["goal_text"],
                "subject": first["subject_name"],
                "names": ", ".join(str(r["author"]) for r in group[:NAMES_SHOWN]),
                "more": max(len(group) - NAMES_SHOWN, 0),
                "tag": Tag("tag-blue", "check", "goals.achievement.waiting", {"count": len(group)}),
            }
        )
    return rows


def explain_context(db: Database, user_id: int) -> dict[str, object]:
    """The first cards to explain, how many there are, and the link to the first hidden one."""
    found = cards_to_explain_today(db, user_id)
    return {
        "to_explain": found.shown,
        "to_explain_total": found.total,
        "to_explain_more": found.total - len(found.shown),
        "to_explain_more_href": (
            f"/subjects/{found.next_subject_id}?tab=cards" if found.next_subject_id else ""
        ),
        "text_lang": text_lang,
    }


@router.get("/")
def today(
    request: Request,
    user: Annotated[dict[str, Value], Depends(current_user)],
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HTMLResponse:
    uid = int(user["id"])  # type: ignore[arg-type]
    materialize(db, clock, user, [int(s["id"]) for s in list_user_subjects(db, uid)])  # type: ignore[arg-type]
    ensure_assignments(db, clock, uid)
    day = local_today(clock, str(user["timezone"]))
    items = load_items(db, uid, day)
    context = {
        "nav": "today",
        "user": user,
        "has_subjects": bool(list_user_subjects(db, uid)),
        "to_do": rows_of(items, buckets.NOW),
        "to_review": rows_of(items, buckets.TO_REVIEW, "?next=/") + achievement_rows(db, uid),
        **explain_context(db, uid),
        "week": week_counts(db, clock, uid),
        "push": push_card(request, settings, db, uid),
    }
    return render(request, "home/today.html", context)
