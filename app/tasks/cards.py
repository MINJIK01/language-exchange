"""What the task screen and the achievement screen show as cards for submitting and reviewing."""

from collections.abc import Callable
from dataclasses import dataclass, field

from app.tasks.tags import Tag

MINE_FIRST = ("todo", "redo")


@dataclass
class Person:
    user_id: int
    name: str
    status: str
    tag: Tag
    late_days: int = 0
    nudgeable: bool = False
    nudge_full: bool = False
    nudged: int = 0
    nudge_url: str = ""
    submissions: list[dict[str, object]] = field(default_factory=list)


@dataclass
class Waiting:
    name: str
    tag: Tag
    s: dict[str, object]
    older: list[dict[str, object]]
    approve_url: str
    redo_url: str
    comment: str = ""
    late_days: int = 0


@dataclass
class Cards:
    """Everything `tasks/_submission_cards.html` needs besides `next_url` and the labels."""

    mine: dict[str, object] | None
    waiting: list[Waiting]
    rest: list[Person]
    total: int
    submitted: int
    mine_first: bool
    can_redo: bool = True
    hide_meaning: bool = False


def build(
    people: list[Person],
    others: list[dict[str, object]],
    viewer_id: int,
    can_review: bool,
    urls: Callable[[int, str], str],
    comment_for: int | None,
    comment: str,
    mine: dict[str, object] | None,
    mine_status: str | None,
    can_redo: bool = True,
) -> Cards:
    """Cards for the viewer: a card per person waiting for their review, the rest as lines.

    `urls(submission_id, action)` is the address a review button posts to.
    """
    by_user = {p.user_id: p for p in people}
    for group in others:
        if int(group["user_id"]) in by_user:  # type: ignore[call-overload]
            by_user[int(group["user_id"])].submissions = group["submissions"]  # type: ignore[call-overload,assignment]
    waiting: list[Waiting] = []
    waiting_ids: set[int] = set()
    for group in others:
        user_id = int(group["user_id"])  # type: ignore[call-overload]
        subs: list[dict[str, object]] = group["submissions"]  # type: ignore[assignment]
        first = subs[0]
        if not (
            can_review
            and user_id in by_user
            and group["status"] == "submitted"
            and first["latest"]
            and not first["result"]
        ):
            continue
        sid = int(first["submission_id"])  # type: ignore[call-overload]
        waiting_ids.add(user_id)
        waiting.append(
            Waiting(
                by_user[user_id].name,
                by_user[user_id].tag,
                first,
                subs[1:],
                urls(sid, "approve"),
                urls(sid, "redo"),
                comment if comment_for == sid else "",
                by_user[user_id].late_days,
            )
        )
    rest = [p for p in people if p.user_id != viewer_id and p.user_id not in waiting_ids]
    return Cards(
        mine=mine,
        waiting=waiting,
        rest=rest,
        total=len(people),
        submitted=sum(p.status in ("submitted", "approved") for p in people),
        mine_first=mine_status in MINE_FIRST,
        can_redo=can_redo,
        hide_meaning=mine_status is not None and mine_status != "approved",
    )
