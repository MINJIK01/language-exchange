from datetime import date

import pytest

from app.subjects import members, service
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    owner = login_as("가온")
    learner = login_as("나래")
    stranger = login_as("마루")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    return owner, learner, stranger, sid


def _post(client, sid, **kw):
    data = {"title": "숙제", "description": "설명", "due_date": "2026-11-10", **kw}
    return client.post(f"/subjects/{sid}/tasks/new", data=data, follow_redirects=False)


def test_new_form_defaults_due_to_tomorrow_in_user_timezone(world):
    owner, _, _, sid = world
    # fixed clock is 2026-11-03 in Asia/Seoul
    assert 'value="2026-11-04"' in owner.get(f"/subjects/{sid}/tasks/new").text


def test_any_member_creates_and_sees_task(world, db):
    for client in world[:2]:
        r = _post(client, world[3])
        assert r.status_code == 303
        page = client.get(r.headers["location"])
        assert page.status_code == 200
        assert "숙제" in page.text and "나래" in page.text
    assert db.execute("SELECT COUNT(*) AS n FROM tasks").rows[0]["n"] == 2


def test_invalid_input_keeps_values_below_title(world):
    owner, _, _, sid = world
    r = _post(owner, sid, title="", description="내용 유지", due_date="2020-01-01")
    assert r.status_code == 400
    assert "내용 유지" in r.text and 'role="alert"' in r.text
    r = _post(owner, sid, title="제목", due_date="abc")
    assert r.status_code == 400
    assert 'role="alert"' in r.text
    assert 'value="제목"' in r.text


def test_description_escaped_with_newlines_and_tabs(world):
    owner, _, _, sid = world
    desc = "<script>x</script>\n[a](javascript:alert(1))\tb"
    r = _post(owner, sid, description=desc)
    page = owner.get(r.headers["location"]).text
    assert "<script>x</script>" not in page
    assert "&lt;script&gt;" in page and "javascript:alert(1)" in page
    assert "&lt;/script&gt;\n[a]" in page and ")" + " b" in page
    assert page.index('role="status"') < page.index("pre-line")


@pytest.mark.parametrize("raw", ["abc", "0", "99999999999999999999", "1", "3"])
def test_bad_task_ids_are_404(world, db, fixed_clock, raw):
    owner, _, _, sid = world
    other = service.create_subject(db, fixed_clock, uid(db, "가온"), "영어", "learn", "helper")[
        "id"
    ]
    create_task(db, fixed_clock, uid(db, "가온"), other, "다른", "", date(2026, 11, 10))
    create_task(db, fixed_clock, uid(db, "가온"), sid, "내", "", date(2026, 11, 10))
    assert owner.get(f"/subjects/{sid}/tasks/{raw}").status_code == 404


def test_non_participant_404(world, db, fixed_clock):
    owner, _, stranger, sid = world
    _post(owner, sid)
    assert stranger.get(f"/subjects/{sid}/tasks/1").status_code == 404
    assert stranger.get(f"/subjects/{sid}/tasks/new").status_code == 404
    assert _post(stranger, sid).status_code == 404


def test_archived_subject_blocks_create_but_reads(world, db, fixed_clock):
    owner, _, _, sid = world
    url = _post(owner, sid).headers["location"]
    service.archive_subject(db, fixed_clock, sid)
    assert owner.get(url).status_code == 200
    assert owner.get(f"/subjects/{sid}/tasks/new").status_code == 409
    assert _post(owner, sid).status_code == 409
