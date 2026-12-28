from fastapi.testclient import TestClient

from app.auth import service
from app.auth.session import COOKIE_NAME


def sign_in(client, db, fixed_clock, name="가온", lang="ko"):
    user = service.create_user(db, fixed_clock, name, "password1", lang=lang)
    client.post("/login", data={"name": name, "password": "password1"})
    return user


def row(db, user_id):
    return service.get_user(db, user_id)


def test_anonymous_redirects(client):
    r = client.get("/me", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=%2Fme"


def test_page_shows_forms(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    r = client.get("/me")
    assert r.status_code == 200
    for action in ("/me/lang", "/me/timezone", "/me/password", "/logout"):
        assert f'method="post" action="{action}"' in r.text
    assert 'autocomplete="current-password"' in r.text
    assert 'autocomplete="new-password"' in r.text


def test_logout_form_works(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    client.post("/logout", follow_redirects=False)
    assert client.get("/me", follow_redirects=False).status_code == 303


def test_change_language(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    r = client.post("/me/lang", data={"lang": "zh"}, follow_redirects=False)
    assert r.status_code == 303
    assert row(db, user["id"])["lang"] == "zh"
    page = client.get("/me")
    assert "修改密码" in page.text and "비밀번호 바꾸기" not in page.text


def test_unsupported_language_rejected(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    r = client.post("/me/lang", data={"lang": "en"}, follow_redirects=False)
    assert r.status_code == 400
    assert row(db, user["id"])["lang"] == "ko"


def test_change_timezone(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    r = client.post("/me/timezone", data={"timezone": "Asia/Shanghai"}, follow_redirects=False)
    assert r.status_code == 303
    assert row(db, user["id"])["timezone"] == "Asia/Shanghai"


def test_invalid_timezone_rejected(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    for bad in ("Mars/Base", "", "../etc", "America"):
        r = client.post("/me/timezone", data={"timezone": bad}, follow_redirects=False)
        assert r.status_code == 400
    assert row(db, user["id"])["timezone"] == "Asia/Seoul"


def test_wrong_current_password(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    before = row(db, user["id"])["password_hash"]
    r = client.post(
        "/me/password",
        data={"current_password": "nope-nope", "new_password": "new-password1"},
        follow_redirects=False,
    )
    assert r.status_code == 400 and "현재 비밀번호가 맞지 않아요" in r.text
    assert row(db, user["id"])["password_hash"] == before


def test_short_new_password(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    before = row(db, user["id"])["password_hash"]
    r = client.post(
        "/me/password",
        data={"current_password": "password1", "new_password": "1234567"},
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert row(db, user["id"])["password_hash"] == before


def test_password_change_signs_out_others_keeps_current(app, client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    other = TestClient(app, raise_server_exceptions=False)
    other.post("/login", data={"name": "가온", "password": "password1"})
    assert other.get("/me", follow_redirects=False).status_code == 200

    r = client.post(
        "/me/password",
        data={"current_password": "password1", "new_password": "new-password1"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and COOKIE_NAME in r.cookies
    stored = str(row(db, user["id"])["password_hash"])
    assert stored.startswith("$argon2id$")

    assert client.get("/me", follow_redirects=False).status_code == 200
    assert other.get("/me", follow_redirects=False).status_code == 303

    fresh = TestClient(app, raise_server_exceptions=False)
    old = fresh.post("/login", data={"name": "가온", "password": "password1"})
    assert old.status_code == 400
    new = fresh.post(
        "/login",
        data={"name": "가온", "password": "new-password1"},
        follow_redirects=False,
    )
    assert new.status_code == 303


def test_saved_notice_after_each_save(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    cases = [
        ("/me/lang", {"lang": "ko"}, "lang"),
        ("/me/timezone", {"timezone": "Asia/Shanghai"}, "timezone"),
        (
            "/me/password",
            {"current_password": "password1", "new_password": "password2"},
            "password",
        ),
    ]
    for url, data, key in cases:
        r = client.post(url, data=data, follow_redirects=False)
        assert r.headers["location"] == f"/me?saved={key}"
        assert 'role="status"' in client.get(f"/me?saved={key}").text


def test_no_notice_without_valid_saved(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    assert 'role="status"' not in client.get("/me").text
    assert 'role="status"' not in client.get("/me?saved=unknown").text


def test_error_before_first_form(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    r = client.post("/me/password", data={"current_password": "x", "new_password": "password2"})
    assert r.text.index('role="alert"') < r.text.index("<form")
