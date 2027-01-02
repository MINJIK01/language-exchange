"""Whole-feature checks: every subject URL's access, name privacy and layout safety."""

import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from app.subjects import invites, members, service
from app.subjects.access import subject_creator

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "/subjects/{subject_id}"


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def _calls(dependant):
    found = {dependant.call}
    for sub in dependant.dependencies:
        found |= _calls(sub)
    return found


def _flatten(routes):
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _flatten(inner.routes)
        else:
            yield route


def subject_routes(app, creator_only=None):
    """(method, path template) of every route under /subjects/{subject_id}."""
    found = []
    for route in _flatten(app.routes):
        if not isinstance(route, APIRoute) or not route.path.startswith(PREFIX):
            continue
        if (
            creator_only is not None
            and (subject_creator in _calls(route.dependant)) != creator_only
        ):
            continue
        found += [(m, route.path) for m in sorted(route.methods - {"HEAD", "OPTIONS"})]
    return found


def fill(path, sid, user_id):
    values = {
        "subject_id": sid,
        "user_id": user_id,
        "invite_id": 1,
        "task_id": 1,
        "goal_id": 1,
        "submission_id": 1,
        "repeat_id": 1,
        "comment_id": 1,
        "card_id": 1,
    }
    return re.sub(r"\{(\w+)(:[^}]*)?\}", lambda m: str(values[m.group(1)]), path)


def snapshot(db):
    tables = ("users", "subjects", "subject_members", "subject_invites")
    return [db.execute(f"SELECT * FROM {t} ORDER BY id").rows for t in tables]


@pytest.fixture
def world(login_as, db, fixed_clock):
    clients = {n: login_as(n) for n in ("가온", "나래", "다솜", "라온", "마루", "바다")}
    o, n, d, r, m, b = (uid(db, x) for x in ("가온", "나래", "다솜", "라온", "마루", "바다"))
    sid = service.create_subject(db, fixed_clock, o, "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, n, "learner")
    members.add_member(db, fixed_clock, sid, d, "learner")
    members.add_member(db, fixed_clock, sid, r, "learner")
    members.leave_subject(db, fixed_clock, sid, d)  # 다솜 left
    members.remove_member(db, fixed_clock, sid, o, r)  # 라온 was removed
    invites.create_invite(db, fixed_clock, sid, "learner")
    return clients, sid, {"owner": o, "member": n, "left": d, "removed": r, "stranger": m}


@pytest.mark.parametrize("who", ["left", "removed", "stranger"])
def test_every_subject_url_is_404_for_non_participants(app, db, world, who):
    clients, sid, ids = world
    client = clients[{"left": "다솜", "removed": "라온", "stranger": "마루"}[who]]
    routes = subject_routes(app)
    assert len(routes) >= 10
    before = snapshot(db)
    for method, path in routes:
        r = client.request(method, fill(path, sid, ids["member"]), follow_redirects=False)
        assert r.status_code == 404, (method, path)
    assert snapshot(db) == before


def test_creator_only_posts_are_404_for_other_members(app, db, world):
    clients, sid, ids = world
    routes = [(m, p) for m, p in subject_routes(app, creator_only=True) if m == "POST"]
    assert {p.removeprefix(PREFIX) for _, p in routes} >= {
        "/rename",
        "/members",
        "/invites",
        "/archive",
        "/unarchive",
        "/members/{user_id}/remove",
        "/invites/{invite_id}/revoke",
    }
    before = snapshot(db)
    for _, path in routes:
        data = {"user_id": ids["stranger"], "name": "바꿈", "role": "learner"}
        r = clients["나래"].post(fill(path, sid, ids["owner"]), data=data, follow_redirects=False)
        assert r.status_code == 404, path
    assert snapshot(db) == before


def test_names_of_people_without_shared_subject_never_appear(app, db, world):
    clients, sid, ids = world
    viewer = clients["가온"]
    # 바다 has no subject, 마루 has only a subject of their own
    service.create_subject(db, app.state.clock, ids["stranger"], "음악", "solo", None)
    token, _ = invites.create_invite(db, app.state.clock, sid, "learner")
    pages = ["/", "/subjects", "/subjects/new", f"/subjects/{sid}", "/me", f"/invite/{token}"]
    for page in pages:
        text = viewer.get(page).text
        for hidden in ("마루", "바다"):
            assert hidden not in text, (page, hidden)
    # 바다 opens no page that shows the others either
    for page in pages:
        text = clients["바다"].get(page).text
        assert "마루" not in text and "나래" not in text, page


def test_loner_name_absent_for_invitee_page_and_candidates(db, world, fixed_clock):
    clients, sid, ids = world
    token, _ = invites.create_invite(db, fixed_clock, sid, "learner")
    text = clients["바다"].get(f"/invite/{token}").text
    assert "수학" in text
    for hidden in ("가온", "나래", "마루"):
        assert hidden not in text


def test_long_names_render_in_flexible_markup(login_as, db, fixed_clock):
    owner = login_as("가" * 20)
    sid = service.create_subject(db, fixed_clock, uid(db, "가" * 20), "과" * 40, "learn", "helper")[
        "id"
    ]
    for page in ("/", "/subjects", f"/subjects/{sid}"):
        r = owner.get(page)
        assert r.status_code == 200
        assert not re.search(r'style="[^"]*width|\swidth="|<pre|<table', r.text), page


def test_no_fixed_width_that_can_overflow_a_phone():
    css = (ROOT / "app/core/static/style.css").read_text()
    assert "overflow-wrap: anywhere" in re.search(r"body\s*\{[^}]*\}", css).group(0)
    # the round add button is a fixed 56px circle
    sized = re.sub(r"(?m:^\.fab)\s*\{[^}]*\}", "", css)
    # the ⋯ menu is at least 168px wide but capped by max-width to the screen
    sized = re.sub(r"(?m:^\.menu)\s*\{[^}]*\}", "", sized)
    for prop, value in re.findall(r"(?<![\w-])((?:min-)?width)\s*:\s*(\d+)px", sized):
        assert int(value) <= 44 or prop == "max-width", (prop, value)
    # nowrap is only allowed for the ellipsized back-link label, card pick lines and tags
    allowed = re.sub(
        r"(\.back-label|\.pick-front|\.pick-back|\.row \.tag|(?m:^\.tag))\s*\{[^}]*\}", "", css
    )
    assert "white-space: nowrap" not in allowed
    assert "text-overflow: ellipsis" in re.search(r"\.back-label\s*\{[^}]*\}", css).group(0)
    for tpl in (ROOT / "app").rglob("*.html"):
        assert not re.search(r'style="[^"]*width|\swidth="\d', tpl.read_text()), tpl


def test_long_titles_in_task_lists_use_flexible_markup(login_as, db, fixed_clock):
    owner = login_as("가" * 20)
    sid = service.create_subject(db, fixed_clock, uid(db, "가" * 20), "과" * 40, "learn", "helper")[
        "id"
    ]
    learner = login_as("나" * 20)
    members.add_member(db, fixed_clock, sid, uid(db, "나" * 20), "learner")
    db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
        " VALUES (?, ?, ?, '2026-11-03', '2026-10-01')",
        (sid, uid(db, "가" * 20), "제" * 80),
    )
    del owner
    for page in ("/", "/tasks"):
        r = learner.get(page)
        assert "제" * 80 in r.text, page
        assert not re.search(r'style="[^"]*width|\swidth="|<pre|<table', r.text), page
