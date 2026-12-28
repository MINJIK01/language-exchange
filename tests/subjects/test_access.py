from typing import Annotated

import pytest
from fastapi import Depends

from app.subjects import service
from app.subjects.access import (
    SubjectAccess,
    subject_creator,
    subject_member,
    writable_subject_creator,
    writable_subject_member,
)


@pytest.fixture
def routes(app):
    @app.get("/t/{subject_id}/member")
    def member(a: Annotated[SubjectAccess, Depends(subject_member)]):
        return {"id": a.subject["id"]}

    @app.get("/t/{subject_id}/creator")
    def creator(a: Annotated[SubjectAccess, Depends(subject_creator)]):
        return {"id": a.subject["id"]}

    @app.post("/t/{subject_id}/write")
    def write(a: Annotated[SubjectAccess, Depends(writable_subject_member)]):
        return {"id": a.subject["id"]}

    @app.post("/t/{subject_id}/write-creator")
    def write_creator(a: Annotated[SubjectAccess, Depends(writable_subject_creator)]):
        return {"id": a.subject["id"]}


@pytest.fixture
def setup(db, fixed_clock, login_as, routes):
    owner = login_as("가온")
    other = login_as("나래")
    stranger = login_as("다솜")
    uid = lambda n: int(db.execute("SELECT id FROM users WHERE name = ?", (n,)).rows[0]["id"])  # noqa: E731
    subject = service.create_subject(db, fixed_clock, uid("가온"), "수학", "solo")
    sid = int(subject["id"])
    db.execute(
        "INSERT INTO subject_members (subject_id, user_id, role, joined_at)"
        " VALUES (?, ?, 'helper', ?)",
        (sid, uid("나래"), "2026-11-02T15:00:00+00:00"),
    )
    return owner, other, stranger, sid, uid


def test_member_passes(setup):
    owner, other, _, sid, _ = setup
    assert owner.get(f"/t/{sid}/member").status_code == 200
    assert other.get(f"/t/{sid}/member").status_code == 200


def test_all_denials_look_the_same(setup, db):
    owner, other, stranger, sid, uid = setup
    db.execute(
        "UPDATE subject_members SET left_at = '2026-11-03T00:00:00+00:00' WHERE user_id = ?",
        (uid("나래"),),
    )
    responses = [
        stranger.get(f"/t/{sid}/member"),
        other.get(f"/t/{sid}/member"),
        owner.get("/t/9999/member"),
    ]
    assert [r.status_code for r in responses] == [404, 404, 404]
    assert len({r.text for r in responses}) == 1


def test_creator_only(setup):
    owner, other, _, sid, _ = setup
    assert owner.get(f"/t/{sid}/creator").status_code == 200
    assert other.get(f"/t/{sid}/creator").status_code == 404


def test_anonymous_redirected_to_login(client, routes, setup):
    _, _, _, sid, _ = setup
    r = client.get(f"/t/{sid}/member?x=1", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/login?next=%2Ft%2F{sid}%2Fmember%3Fx%3D1"


def test_archived_rejects_writes_but_allows_reads(setup, db, fixed_clock):
    owner, other, _, sid, _ = setup
    assert owner.post(f"/t/{sid}/write").status_code == 200
    service.archive_subject(db, fixed_clock, sid)
    assert owner.post(f"/t/{sid}/write").status_code == 409
    assert owner.post(f"/t/{sid}/write-creator").status_code == 409
    assert other.post(f"/t/{sid}/write").status_code == 409
    assert other.post(f"/t/{sid}/write-creator").status_code == 404
    assert owner.get(f"/t/{sid}/member").status_code == 200


@pytest.mark.parametrize("bad", ["abc", "1.5", "0", "-1", "9223372036854775808"])
def test_odd_subject_ids_look_like_not_a_participant(setup, bad):
    owner, _, stranger, sid, _ = setup
    for method, path in (("get", "member"), ("post", "write")):
        expected = getattr(stranger, method)(f"/t/{sid}/{path}")
        got = getattr(owner, method)(f"/t/{bad}/{path}")
        assert expected.status_code == 404
        assert (got.status_code, got.text) == (404, expected.text)


def test_archived_write_shows_localized_page(setup, db, fixed_clock):
    owner, _, _, sid, _ = setup
    service.archive_subject(db, fixed_clock, sid)
    ko = owner.post(f"/t/{sid}/write", headers={"Accept-Language": "ko"})
    assert ko.status_code == 409
    assert "지금은 바꿀 수 없어요" in ko.text


def test_archived_write_uses_user_language(app, db, fixed_clock, login_as, routes):
    zh = login_as("민", lang="zh")
    uid = int(db.execute("SELECT id FROM users WHERE name = '민'").rows[0]["id"])
    sid = int(service.create_subject(db, fixed_clock, uid, "수학", "solo")["id"])
    service.archive_subject(db, fixed_clock, sid)
    r = zh.post(f"/t/{sid}/write", headers={"Accept-Language": "ko"})
    assert r.status_code == 409
    assert "现在无法修改" in r.text
