from datetime import timedelta
from typing import Annotated

import pytest
from fastapi import Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse

from app.auth import service
from app.auth.session import (
    COOKIE_NAME,
    clear_session_cookie,
    current_user,
    make_cookie_value,
    optional_user,
    safe_next,
    set_session_cookie,
)


@pytest.fixture
def user(db, fixed_clock):
    return service.create_user(db, fixed_clock, "가온", "password1", lang="zh")


@pytest.fixture
def routes(app, fixed_clock, settings):
    @app.get("/whoami")
    def me(u: Annotated[dict, Depends(current_user)]):
        return PlainTextResponse(str(u["id"]))

    @app.get("/opt")
    def opt(u: Annotated[dict | None, Depends(optional_user)]):
        return PlainTextResponse("anon" if u is None else str(u["id"]))

    @app.get("/gone")
    def gone(u: Annotated[dict, Depends(current_user)]):
        raise HTTPException(404)

    @app.get("/login-as/{uid}")
    def login_as(uid: int, request: Request):
        r = PlainTextResponse("ok")
        set_session_cookie(r, request, settings, fixed_clock, service.get_user(app.state.db, uid))
        return r


def cookie_for(settings, clock, user):
    return make_cookie_value(settings, clock, user)


def test_valid_cookie(client, routes, user, settings, fixed_clock):
    client.cookies.set(COOKIE_NAME, cookie_for(settings, fixed_clock, user))
    r = client.get("/whoami")
    assert r.status_code == 200 and r.text == str(user["id"])


def test_no_cookie_redirects(client, routes):
    r = client.get("/whoami?a=1", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login?next=%2Fwhoami%3Fa%3D1"
    assert client.get("/opt").text == "anon"


@pytest.mark.parametrize(
    "mangle", [lambda v: v[:-2] + "00", lambda v: "x" + v, lambda v: "junk", lambda v: "a.b"]
)
def test_tampered(client, routes, user, settings, fixed_clock, mangle):
    client.cookies.set(COOKIE_NAME, mangle(cookie_for(settings, fixed_clock, user)))
    r = client.get("/opt")
    assert r.status_code == 200 and r.text == "anon"
    assert client.get("/whoami", follow_redirects=False).status_code == 303


def test_wrong_secret(client, routes, user, settings, fixed_clock):
    from dataclasses import replace

    value = cookie_for(replace(settings, session_secret="other"), fixed_clock, user)
    client.cookies.set(COOKIE_NAME, value)
    assert client.get("/opt").text == "anon"


def test_expiry(client, routes, user, settings, fixed_clock):
    client.cookies.set(COOKIE_NAME, cookie_for(settings, fixed_clock, user))
    fixed_clock.advance(timedelta(days=89))
    assert client.get("/opt").text == str(user["id"])
    # The 89-day request reissued the cookie (sliding expiry); test 90 days on an unused one.
    client.cookies.set(COOKIE_NAME, cookie_for(settings, fixed_clock, user))
    fixed_clock.advance(timedelta(days=90))
    assert client.get("/opt").text == "anon"


def test_reissue_only_after_a_day(client, routes, user, settings, fixed_clock):
    client.cookies.set(COOKIE_NAME, cookie_for(settings, fixed_clock, user))
    fixed_clock.advance(timedelta(hours=23))
    assert "set-cookie" not in client.get("/whoami").headers
    fixed_clock.advance(timedelta(hours=2))
    assert COOKIE_NAME in client.get("/whoami").headers["set-cookie"]


def test_route_clear_wins_over_refresh(client, app, routes, user, settings, fixed_clock):
    @app.get("/logout-test")
    def logout_test(u: Annotated[dict, Depends(current_user)]):
        r = PlainTextResponse("bye")
        clear_session_cookie(r)
        return r

    client.cookies.set(
        COOKIE_NAME, cookie_for(settings, fixed_clock, user), domain="testserver.local"
    )
    fixed_clock.advance(timedelta(hours=25))
    r = client.get("/logout-test")
    assert r.status_code == 200
    assert client.get("/opt").text == "anon"


def test_route_set_wins_over_refresh(client, app, routes, user, settings, fixed_clock, db):
    @app.get("/change-pw-test")
    def change_pw_test(request: Request, u: Annotated[dict, Depends(current_user)]):
        db.execute(
            "UPDATE users SET password_changed_at = ? WHERE id = ?",
            (fixed_clock.now().isoformat(), u["id"]),
        )
        r = PlainTextResponse("changed")
        set_session_cookie(r, request, settings, fixed_clock, service.get_user(db, u["id"]))
        return r

    client.cookies.set(COOKIE_NAME, cookie_for(settings, fixed_clock, user))
    fixed_clock.advance(timedelta(hours=25))
    assert client.get("/change-pw-test").status_code == 200
    assert client.get("/opt").text == str(user["id"])


def test_deleted_user(client, routes, user, settings, fixed_clock, db):
    client.cookies.set(COOKIE_NAME, cookie_for(settings, fixed_clock, user))
    db.execute("DELETE FROM users WHERE id = ?", (user["id"],))
    assert client.get("/opt").text == "anon"


def test_password_change_invalidates(client, routes, user, settings, fixed_clock, db):
    client.cookies.set(COOKIE_NAME, cookie_for(settings, fixed_clock, user))
    fixed_clock.advance(timedelta(minutes=5))
    db.execute(
        "UPDATE users SET password_changed_at = ? WHERE id = ?",
        (fixed_clock.now().isoformat(), user["id"]),
    )
    assert client.get("/opt").text == "anon"


def test_cookie_flags(client, routes, user):
    http = client.get(f"/login-as/{user['id']}").headers["set-cookie"].lower()
    assert "httponly" in http and "samesite=lax" in http and "secure" not in http
    https = client.get(f"https://testserver/login-as/{user['id']}").headers["set-cookie"].lower()
    assert "secure" in https and "httponly" in https


@pytest.mark.parametrize(
    "value", ["https://evil.com", "//evil.com", "/\\evil.com", "me", "", None, "/a\r\nb"]
)
def test_safe_next_rejects(value):
    assert safe_next(value) == "/"


def test_safe_next_allows():
    assert safe_next("/me") == "/me"
    assert safe_next("/me?x=1") == "/me?x=1"


def test_lang_applied_to_404(client, routes, user, settings, fixed_clock, app):
    client.cookies.set(COOKIE_NAME, cookie_for(settings, fixed_clock, user))
    r = client.get("/gone", headers={"accept-language": "ko"})
    assert r.status_code == 404
    assert 'lang="zh' in r.text
