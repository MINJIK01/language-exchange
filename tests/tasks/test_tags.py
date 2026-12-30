from datetime import UTC, date, datetime, timedelta

import pytest

from app.core.clock import FixedClock, local_today
from app.core.i18n import MESSAGES_DIR, Translator, load_messages
from app.tasks.tags import compute_tag, late_days

DUE = date(2026, 11, 10)


@pytest.mark.parametrize(
    ("offset", "css", "key"),
    [
        (1, "tag-gray", "tasks.tag.due_weekday"),
        (0, "tag-yellow", "tasks.tag.due_today"),
        (-1, "tag-red", "tasks.tag.missed"),
    ],
)
def test_todo_around_due(offset, css, key):
    tag = compute_tag("todo", DUE, DUE - timedelta(days=offset))
    assert (tag.css_class, tag.key) == (css, key)


def test_seven_days_is_weekday_eight_is_date():
    seven = compute_tag("todo", DUE, DUE - timedelta(days=7))
    eight = compute_tag("todo", DUE, DUE - timedelta(days=8))
    assert (seven.css_class, seven.key) == ("tag-gray", "tasks.tag.due_weekday")
    assert (eight.css_class, eight.key) == ("tag-gray", "tasks.tag.due_date")
    assert eight.params == {"month": "date.month.m11", "day": 10}


@pytest.mark.parametrize(
    ("status", "css"),
    [("redo", "tag-yellow"), ("submitted", "tag-blue"), ("approved", "tag-green")],
)
def test_non_todo_statuses_ignore_due(status, css):
    tag = compute_tag(status, DUE, DUE + timedelta(days=5))
    assert tag.css_class == css
    assert tag.key == f"tasks.tag.{status}"


def test_other_persons_todo_before_due_is_not_submitted():
    for offset in (0, 1, 8):
        tag = compute_tag("todo", DUE, DUE - timedelta(days=offset), mine=False)
        assert (tag.css_class, tag.key) == ("tag-gray", "tasks.tag.not_submitted")


def test_other_persons_todo_after_due_is_missed():
    assert compute_tag("todo", DUE, DUE + timedelta(days=1), mine=False).css_class == "tag-red"


def test_same_instant_differs_by_timezone():
    clock = FixedClock(datetime(2026, 11, 10, 20, 0, tzinfo=UTC))
    seoul = compute_tag("todo", DUE, local_today(clock, "Asia/Seoul"))
    new_york = compute_tag("todo", DUE, local_today(clock, "America/New_York"))
    assert seoul.css_class == "tag-red"
    assert new_york.css_class == "tag-yellow"


def test_late_days():
    assert late_days(DUE, DUE + timedelta(days=3)) == 3
    assert late_days(DUE, DUE - timedelta(days=1)) == 0


@pytest.mark.parametrize(
    ("lang", "offset", "expected"),
    [
        ("en", 3, "Due Fri"),
        ("en", 0, "Due today"),
        ("en", 20, "Due Jan 15"),
        ("ko", 3, "금요일까지"),
        ("ko", 20, "1월 15일까지"),
        ("zh", 3, "周五截止"),
        ("zh", 20, "1月15日截止"),
    ],
)
def test_due_wording_per_language(lang, offset, expected):
    today = date(2026, 12, 26) if offset == 20 else date(2026, 1, 12)
    due = date(2027, 1, 15) if offset == 20 else today + timedelta(days=offset)
    if offset == 3:
        due = date(2026, 1, 16)  # a Friday
        today = due - timedelta(days=3)
    tag = compute_tag("todo", due, today)
    translator = Translator(load_messages(MESSAGES_DIR))
    assert translator.t(lang, tag.key, **tag.params) == expected


def test_partial_renders_class_svg_and_text(client):
    templates = client.app.state.templates
    html = templates.get_template("tasks/_tag.html").render(
        tag=compute_tag("approved", DUE, DUE),
        late_days=2,
        t=lambda key, **kw: client.app.state.translator.t("ko", key, **kw),
    )
    assert "tag-green" in html
    assert "<svg" in html
    assert "확인됨" in html
    assert "2일 늦게 제출" in html
