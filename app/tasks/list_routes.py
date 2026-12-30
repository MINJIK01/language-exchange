from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from app.auth.session import current_user
from app.core.clock import Clock, local_today
from app.core.db import Database, Value
from app.core.deps import get_clock, get_db
from app.core.templating import render
from app.tasks import buckets
from app.tasks.queries import Item, load_items
from app.tasks.service import ensure_assignments
from app.tasks.tags import Tag

router = APIRouter()

DONE_LIMIT = 50
# (bucket, title key) from top to bottom; the done group is folded below these.
SECTIONS = (
    (buckets.NOW, "tasks.all.now"),
    (buckets.THIS_WEEK, "tasks.all.this_week"),
    (buckets.LATER, "tasks.all.later"),
    (buckets.WAITING, "tasks.all.waiting"),
)


def row_tag(item: Item) -> Tag:
    """The tag of a row; to-review rows say how many people wait for the viewer."""
    info = item.info
    if info.bucket == buckets.TO_REVIEW:
        return Tag("tag-blue", "check", "tasks.tag.waiting_count", {"count": info.waiting_count})
    return info.tag


def row_sub(item: Item) -> str:
    """Second line: the subject name, or 'name · subject' for work waiting for review."""
    info = item.info
    if info.bucket != buckets.TO_REVIEW:
        return item.subject_name
    names = ", ".join(info.waiting_names)
    if info.waiting_more:
        names += f" +{info.waiting_more}"
    return f"{names} · {item.subject_name}"


def to_row(item: Item, suffix: str = "") -> dict[str, Value | Tag]:
    return {
        "href": f"/subjects/{item.subject_id}/tasks/{item.task_id}{suffix}",
        "title": item.title,
        "sub": row_sub(item),
        "tag": row_tag(item),
    }


def rows_of(items: list[Item], bucket: str, suffix: str = "") -> list[dict[str, Value | Tag]]:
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
) -> HTMLResponse:
    uid = int(user["id"])  # type: ignore[arg-type]
    ensure_assignments(db, clock, uid)
    items = load_items(db, uid, local_today(clock, str(user["timezone"])))
    sections = [(key, rows_of(items, bucket)) for bucket, key in SECTIONS]
    context = {
        "nav": "today",
        "user": user,
        "sections": [(key, rows) for key, rows in sections if rows],
        "done": rows_of(items, buckets.DONE)[:DONE_LIMIT],
    }
    return render(request, "tasks/list.html", context)
