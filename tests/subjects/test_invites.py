import logging
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth import service as auth
from app.core.errors import RedactInviteTokens
from app.subjects import invites, members, service


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def make(db, clock, owner, kind="learn", role="helper", name="수학"):
    return service.create_subject(db, clock, owner, name, kind, role)


def setup(login_as, db, clock, kind="learn", role="helper"):
    owner = login_as("가온")
    subject = make(db, clock, uid(db, "가온"), kind, role)
    token, row = invites.create_invite(db, clock, subject["id"], "learner")
    return owner, subject, token, row


def new_client(app):
    return TestClient(app, raise_server_exceptions=False)


def test_only_hash_is_stored(login_as, db, fixed_clock):
    _, _, token, row = setup(login_as, db, fixed_clock)
    dump = str(db.execute("SELECT * FROM subject_invites").rows)
    assert token not in dump
    assert row["token_hash"] == invites.hash_token(token)
    assert len(row["token_hash"]) == 64


def test_expiry_boundary(login_as, db, fixed_clock):
    _, _, token, row = setup(login_as, db, fixed_clock)
    fixed_clock.advance(timedelta(days=7) - timedelta(seconds=1))
    assert invites.find_live_invite(db, fixed_clock, token)
    fixed_clock.advance(timedelta(seconds=1))
    assert invites.find_live_invite(db, fixed_clock, token) is None


def test_join_just_before_expiry_and_404_after(login_as, db, fixed_clock, app):
    _, subject, token, _ = setup(login_as, db, fixed_clock)
    guest = login_as("나래")
    fixed_clock.advance(timedelta(days=7) - timedelta(seconds=1))
    r = guest.post(f"/invite/{token}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/subjects/{subject['id']}"
    assert token not in r.headers["location"]
    fixed_clock.advance(timedelta(seconds=1))
    other = login_as("다온")
    assert other.get(f"/invite/{token}").status_code == 404
    assert other.post(f"/invite/{token}").status_code == 404


def test_all_dead_links_give_the_same_404_body(login_as, db, fixed_clock, app):
    owner, subject, token, row = setup(login_as, db, fixed_clock)
    off, _ = invites.create_invite(db, fixed_clock, subject["id"], "learner")
    assert invites.revoke_invite(
        db, fixed_clock, subject["id"], invites.find_live_invite(db, fixed_clock, off)["id"]
    )
    arch = make(db, fixed_clock, uid(db, "가온"), name="옛날")
    arch_token, _ = invites.create_invite(db, fixed_clock, arch["id"], "learner")
    service.archive_subject(db, fixed_clock, arch["id"])
    guest = login_as("나래")
    members.add_member(db, fixed_clock, subject["id"], uid(db, "나래"), "learner")
    members.remove_member(db, fixed_clock, subject["id"], uid(db, "가온"), uid(db, "나래"))
    anon = new_client(app)
    bodies = {anon.get(f"/invite/{t}").text for t in (off, arch_token, "nope", token)}
    assert len(bodies) == 1
    assert anon.get("/invite/nope").status_code == 404
    assert guest.get(f"/invite/{token}").status_code == 404


def test_logged_in_sees_subject_and_role_then_joins(login_as, db, fixed_clock):
    _, subject, token, _ = setup(login_as, db, fixed_clock)
    guest = login_as("나래")
    page = guest.get(f"/invite/{token}")
    assert "수학" in page.text and "배우는 사람" in page.text
    guest.post(f"/invite/{token}")
    row = db.execute("SELECT role FROM subject_members WHERE user_id = ?", (uid(db, "나래"),)).rows
    assert row == [{"role": "learner"}]


def test_existing_member_keeps_role_and_is_redirected(login_as, db, fixed_clock):
    owner, subject, token, _ = setup(login_as, db, fixed_clock)
    r = owner.post(f"/invite/{token}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/subjects/{subject['id']}"
    assert owner.get(f"/invite/{token}", follow_redirects=False).status_code == 303
    role = db.execute(
        "SELECT role FROM subject_members WHERE user_id = ?", (uid(db, "가온"),)
    ).rows[0]["role"]
    assert role == "helper"


def test_roles_by_kind(login_as, db, fixed_clock):
    login_as("가온")
    owner = uid(db, "가온")
    solo = make(db, fixed_clock, owner, "solo", None, "혼자")
    together = make(db, fixed_clock, owner, "together", None, "함께")
    assert invites.create_invite(db, fixed_clock, solo["id"], "learner")[1]["role"] == "helper"
    assert invites.create_invite(db, fixed_clock, together["id"], "helper")[1]["role"] == "learner"
    assert invites.create_invite(db, fixed_clock, 1, "helper")[1]["role"] == "helper"


def test_signup_through_invite_logs_in_and_joins(login_as, db, fixed_clock, app):
    _, subject, token, _ = setup(login_as, db, fixed_clock)
    anon = new_client(app)
    page = anon.get(f"/invite/{token}")
    assert 'name="password"' in page.text
    assert f"/login?next=/invite/{token}" in page.text
    r = anon.post(
        f"/invite/{token}", data={"name": "새내기", "password": "password1"}, follow_redirects=False
    )
    assert r.status_code == 303 and r.headers["location"] == f"/subjects/{subject['id']}"
    assert anon.get(f"/subjects/{subject['id']}").status_code == 200
    assert uid(db, "새내기")


def test_signup_with_taken_name_creates_nothing(login_as, db, fixed_clock, app):
    _, _, token, _ = setup(login_as, db, fixed_clock)
    members_before = db.execute("SELECT COUNT(*) AS n FROM subject_members").rows[0]["n"]
    users_before = db.execute("SELECT COUNT(*) AS n FROM users").rows[0]["n"]
    r = new_client(app).post(f"/invite/{token}", data={"name": "가온", "password": "password1"})
    assert r.status_code == 400
    assert db.execute("SELECT COUNT(*) AS n FROM subject_members").rows[0]["n"] == members_before
    assert db.execute("SELECT COUNT(*) AS n FROM users").rows[0]["n"] == users_before


def test_login_returns_to_invite_then_join(login_as, db, fixed_clock, app):
    _, _, token, _ = setup(login_as, db, fixed_clock)
    auth.create_user(db, fixed_clock, "나래", "password1")
    c = new_client(app)
    r = c.post(
        "/login",
        data={"name": "나래", "password": "password1", "next": f"/invite/{token}"},
        follow_redirects=False,
    )
    assert r.headers["location"] == f"/invite/{token}"
    assert "참여" in c.get(f"/invite/{token}").text


def test_create_shows_link_once_with_buttons(login_as, db, fixed_clock):
    owner, subject, _, _ = setup(login_as, db, fixed_clock)
    r = owner.post(f"/subjects/{subject['id']}/invites", data={"role": "learner"})
    assert r.status_code == 200
    assert "/invite/" in r.text and "data-invite-copy" in r.text
    assert "data-invite-share hidden" in r.text and "/static/invite.js" in r.text
    assert "수학 과목에 초대해요." in r.text
    assert owner.get("/static/invite.js").status_code == 200
    token = r.text.split("/invite/")[1].split('"')[0]
    detail = owner.get(f"/subjects/{subject['id']}/manage")
    assert token not in detail.text and "/invite/" not in detail.text
    assert "까지" in detail.text and "끄기" in detail.text


def test_create_in_zh(login_as, db, fixed_clock):
    owner = login_as("가온", lang="zh")
    subject = make(db, fixed_clock, uid(db, "가온"))
    r = owner.post(f"/subjects/{subject['id']}/invites", data={"role": "learner"})
    assert "复制" in r.text and "分享" in r.text and "已复制" in r.text


def test_revoke_turns_link_off(login_as, db, fixed_clock):
    owner, subject, token, row = setup(login_as, db, fixed_clock)
    r = owner.post(f"/subjects/{subject['id']}/invites/{row['id']}/revoke", follow_redirects=False)
    assert r.status_code == 303
    assert invites.find_live_invite(db, fixed_clock, token) is None
    r = owner.post(f"/subjects/{subject['id']}/invites/{row['id']}/revoke")
    assert r.status_code == 404


def test_revoke_with_bad_invite_id_is_404(login_as, db, fixed_clock):
    owner, subject, token, _ = setup(login_as, db, fixed_clock)
    for bad in ("abc", "99999999999999999999999", "0", "-1", "9999"):
        r = owner.post(f"/subjects/{subject['id']}/invites/{bad}/revoke")
        assert r.status_code == 404
    assert invites.find_live_invite(db, fixed_clock, token) is not None


def test_non_creators_get_404_and_nothing_changes(login_as, db, fixed_clock):
    _, subject, token, row = setup(login_as, db, fixed_clock)
    member = login_as("나래")
    members.add_member(db, fixed_clock, subject["id"], uid(db, "나래"), "learner")
    left = login_as("다온")
    members.add_member(db, fixed_clock, subject["id"], uid(db, "다온"), "learner")
    members.leave_subject(db, fixed_clock, subject["id"], uid(db, "다온"))
    stranger = login_as("라온")
    before = db.execute("SELECT * FROM subject_invites").rows
    for c in (member, left, stranger):
        assert (
            c.post(f"/subjects/{subject['id']}/invites", data={"role": "learner"}).status_code
            == 404
        )
        r = c.post(f"/subjects/{subject['id']}/invites/{row['id']}/revoke")
        assert r.status_code == 404
    assert db.execute("SELECT * FROM subject_invites").rows == before
    assert "초대 링크" not in member.get(f"/subjects/{subject['id']}").text


def test_creating_with_bad_role_for_learn_is_400(login_as, db, fixed_clock):
    owner, subject, _, _ = setup(login_as, db, fixed_clock)
    r = owner.post(f"/subjects/{subject['id']}/invites", data={"role": "x"})
    assert r.status_code == 400


def test_log_filter_hides_token():
    record = logging.LogRecord(
        "uvicorn.access", 20, "", 0, "%s %s %s", ("c", "GET", "/invite/abc"), None
    )
    RedactInviteTokens().filter(record)
    assert "abc" not in record.getMessage()


def _count(db, table):
    return db.execute(f"SELECT COUNT(*) AS n FROM {table}").rows[0]["n"]


def _end_link_after_check(monkeypatch, end):
    """Run `end` right after the route found the link live, before the signup batch."""
    real = invites.find_live_invite
    calls = []

    def find(db, clock, token):
        found = real(db, clock, token)
        if not calls:
            calls.append(1)
            end(db, clock)
        return found

    monkeypatch.setattr(invites, "find_live_invite", find)


@pytest.mark.parametrize("how", ["revoke", "archive"])
def test_signup_when_link_ends_before_join_is_404_and_creates_no_user(
    login_as, db, fixed_clock, app, monkeypatch, how
):
    _, subject, token, row = setup(login_as, db, fixed_clock)

    def end(db, clock):
        if how == "revoke":
            invites.revoke_invite(db, clock, subject["id"], row["id"])
        else:
            service.archive_subject(db, clock, subject["id"])

    _end_link_after_check(monkeypatch, end)
    users, joined = _count(db, "users"), _count(db, "subject_members")
    r = new_client(app).post(f"/invite/{token}", data={"name": "새내기", "password": "password1"})
    assert r.status_code == 404
    assert r.text == new_client(app).get("/invite/nope").text
    assert _count(db, "users") == users
    assert _count(db, "subject_members") == joined


def test_new_link_sits_under_title_before_first_h2(login_as, db, fixed_clock):
    owner, subject, _, _ = setup(login_as, db, fixed_clock)
    r = owner.post(f"/subjects/{subject['id']}/invites", data={"role": "learner"})
    h2 = r.text.index("<h2")
    assert r.text.index("/invite/") < h2
    assert r.text.index("data-invite-copy") < h2 and r.text.index("data-invite-share") < h2
    assert "<svg" in r.text and "http://" not in r.text.split("<h1")[1].split("<h2")[0].replace(
        "http://testserver", ""
    )
    again = owner.get(f"/subjects/{subject['id']}/manage")
    assert "data-invite-copy" not in again.text


def test_missing_role_error_is_before_first_h2(login_as, db, fixed_clock):
    owner, subject, _, _ = setup(login_as, db, fixed_clock)
    r = owner.post(f"/subjects/{subject['id']}/invites", data={})
    assert r.status_code == 400
    assert 'role="alert"' in r.text and r.text.index('role="alert"') < r.text.index("<h2")
