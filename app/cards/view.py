"""What the card screens need beyond the rules: names, dates and text languages."""

import re

from app.cards import service
from app.core.db import Database
from app.subjects.access import SubjectAccess
from app.tasks.times import local_date

_HANGUL = re.compile(r"[ᄀ-ᇿ㄰-㆏가-힯]")
_HAN = re.compile(r"[㐀-䶿一-鿿]")
LONG_FRONT = 10


def text_lang(text: str) -> str:
    """'ko' for text with Hangul only, 'zh-Hans' for Han characters without Hangul, else ''."""
    hangul, han = _HANGUL.search(text), _HAN.search(text)
    if hangul and han:
        return ""
    if hangul:
        return "ko"
    return "zh-Hans" if han else ""


def user_names(db: Database, user_ids: set[int]) -> dict[int, str]:
    """Names for the ids in one query."""
    if not user_ids:
        return {}
    marks = ", ".join("?" for _ in user_ids)
    rows = db.execute(f"SELECT id, name FROM users WHERE id IN ({marks})", tuple(user_ids)).rows
    return {int(r["id"]): str(r["name"]) for r in rows}  # type: ignore[arg-type]


def _ids(cards: list[service.Card]) -> set[int]:
    ids: set[int] = set()
    for card in cards:
        ids.add(int(card["created_by"]))  # type: ignore[arg-type]
        if card["filled_by"] is not None:
            ids.add(int(card["filled_by"]))  # type: ignore[arg-type]
    return ids


def tab_context(db: Database, access: SubjectAccess, page: int) -> dict[str, object]:
    """The card tab: three groups, the people they name and paging, in a fixed number of queries."""
    subject_id = int(access.subject["id"])  # type: ignore[arg-type]
    me = int(access.user["id"])  # type: ignore[arg-type]
    lists = service.list_cards(db, subject_id, me, page)
    shown = lists.to_explain + lists.waiting + lists.cards
    tz = str(access.user["timezone"])
    names = user_names(db, _ids(lists.to_explain))
    return {
        "lists": lists,
        "asker_names": names,
        "created_days": {int(c["id"]): local_date(str(c["created_at"]), tz) for c in shown},  # type: ignore[arg-type]
        "page": max(page, 1),
        "text_lang": text_lang,
        "total": service.card_count(db, subject_id),
        "filled_total": service.filled_count(db, subject_id),
    }
