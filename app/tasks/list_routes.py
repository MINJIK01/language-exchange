from math import ceil
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.auth.session import current_user
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.subjects.board import PAGE_SIZE, parse_page, row_tag
from app.subjects.overview import list_user_subjects
from app.tasks import buckets
from app.tasks.queries import Item, load_items
from app.tasks.recurrence import materialize
from app.tasks.service import ensure_assignments
from app.tasks.tags import Tag

router = APIRouter()

# Top to bottom, the same groups as the subject screen; the done group is folded below.
SECTIONS = tuple(b for b in buckets.BUCKETS if b != buckets.DONE)


def row_sub(item: Item) -> tuple[str, int]:
    """Names for the second line ('names · subject') and how many more people there are."""
    info = item.info
    if info.bucket not in (buckets.TO_REVIEW, buckets.MISSED_BY_OTHERS):
        return "", 0
    return ", ".join(info.waiting_names), info.waiting_more


def to_row(item: Item, suffix: str = "") -> dict[str, Value | Tag | tuple[int, ...]]:
    names, more = row_sub(item)
    return {
        "href": f"/subjects/{item.subject_id}/tasks/{item.task_id}{suffix}",
        "title": item.title,
        "subject": item.subject_name,
        "names": names,
        "more": more,
        "people": len(item.info.waiting_names) + more if names else 0,
        "first_name": item.info.waiting_names[0] if names else "",
        "tag": row_tag(item.info),
        "repeat": item.repeat_days,
        "comments": item.comments,
        "nudger": item.nudger,
    }


def rows_of(
    items: list[Item], bucket: str, suffix: str = ""
) -> list[dict[str, Value | Tag | tuple[int, ...]]]:
    """Rows of one group, in the order `group_tasks` sorts them."""
    group = [i for i in items if i.info.bucket == bucket]
    if bucket == buckets.DONE:
        group.sort(key=lambda i: (i.info.view.completed_at, i.task_id), reverse=True)  # type: ignore[union-attr]
    else:
        group.sort(key=lambda i: (i.info.view.due_date, i.task_id))  # type: ignore[union-attr]
    return [to_row(i, suffix) for i in group]


@router.get("/tasks")
def all_tasks(
    request: Request,
    user: Annotated[dict[str, Value], Depends(current_user)],
    db: Annotated[Database, Depends(get_db)],
    clock: Annotated[Clock, Depends(get_clock)],
    page: str = "1",
) -> HTMLResponse:
    uid = int(user["id"])  # type: ignore[arg-type]
    materialize(db, clock, user, [int(s["id"]) for s in list_user_subjects(db, uid)])  # type: ignore[arg-type]
    ensure_assignments(db, clock, uid)
    items = load_items(db, uid, local_today(clock, str(user["timezone"])))
    sections = [(b, rows_of(items, b)) for b in SECTIONS]
    done = rows_of(items, buckets.DONE)
    number = min(parse_page(page), max(1, ceil(len(done) / PAGE_SIZE)))
    start = (number - 1) * PAGE_SIZE
    context = {
        "nav": "today",
        "user": user,
        "sections": [(f"subjects.bucket.{b}", rows) for b, rows in sections if rows],
        "done": done[start : start + PAGE_SIZE],
        "done_total": len(done),
        "page": number,
        "has_next": len(done) > start + PAGE_SIZE,
    }
    return render(request, "tasks/list.html", context)
