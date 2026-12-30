import unicodedata

import pytest

from app.auth import service
from app.auth.session import COOKIE_NAME

CODE = "test-invite"


def join(client, name="가온", password="password1", code=CODE, headers=None, **extra):
    return client.post(
        f"/join/{code}",
        data={"name": name, "password": password, **extra},
        headers=headers,
        follow_redirects=False,
    )


def count(app):
    return app.state.db.execute("SELECT COUNT(*) AS n FROM users").rows[0]["n"]


def test_form_with_right_code(client):
    r = client.get(f"/join/{CODE}")
    assert r.status_code == 200
    assert 'autocomplete="username"' in r.text and 'autocomplete="new-password"' in r.text


def test_wrong_code_get(client):
    r = client.get("/join/nope")
    assert r.status_code == 404 and "초대 링크가 맞지 않아요" in r.text
    z = client.get("/join/nope", headers={"Accept-Language": "zh-CN"})
    assert z.status_code == 404 and "邀请链接不正确" in z.text


def test_wrong_code_post_creates_nothing(client, app):
    r = join(client, code="nope")
    assert r.status_code == 404 and count(app) == 0


def test_signup_logs_in(client):
    r = join(client)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert COOKIE_NAME in r.cookies
    assert "가온" in client.get("/").text


@pytest.mark.parametrize("variant", ["가온", unicodedata.normalize("NFD", "가온"), " 가온 "])
def test_duplicate_name(client, app, variant):
    join(client)
    client.cookies.clear()
    r = join(client, name=variant)
    assert r.status_code == 400 and "다른 이름을 골라 주세요" in r.text
    assert count(app) == 1 and COOKIE_NAME not in r.cookies


def test_duplicate_case_variant(client, app):
    join(client, name="Alice")
    client.cookies.clear()
    r = join(client, name="aLICE")
    assert r.status_code == 400 and "다른 이름을 골라 주세요" in r.text
    assert count(app) == 1


def test_password_length(client, app):
    r = join(client, password="1234567")
    assert r.status_code == 400 and count(app) == 0
    assert join(client, password="12345678").status_code == 303


def test_lang_from_accept_language(client, app):
    join(client, headers={"Accept-Language": "zh-CN"})
    assert app.state.db.execute("SELECT lang FROM users").rows[0]["lang"] == "zh"


@pytest.mark.parametrize(
    "header, expected",
    [("fr-FR", "en"), ("en-US", "en"), ("ko-KR", "ko"), (None, "ko")],
)
def test_lang_decided_at_join(client, app, header, expected):
    join(client, headers={"Accept-Language": header} if header else None)
    assert app.state.db.execute("SELECT lang FROM users").rows[0]["lang"] == expected


def test_join_does_not_change_existing_users_lang(client, app):
    join(client, name="가온", headers={"Accept-Language": "zh-CN"})
    client.cookies.clear()
    join(client, name="나래", headers={"Accept-Language": "fr-FR"})
    langs = {
        r["name"]: r["lang"] for r in app.state.db.execute("SELECT name, lang FROM users").rows
    }
    assert langs == {"가온": "zh", "나래": "en"}


@pytest.mark.parametrize(
    "tz, expected",
    [
        ("Invalid/Zone", "Asia/Seoul"),
        ("", "Asia/Seoul"),
        (None, "Asia/Seoul"),
        ("America/New_York", "America/New_York"),
    ],
)
def test_timezone(client, app, tz, expected):
    extra = {} if tz is None else {"timezone": tz}
    join(client, **extra)
    assert app.state.db.execute("SELECT timezone FROM users").rows[0]["timezone"] == expected


def test_timezone_script_served_and_referenced(client):
    assert client.get("/static/timezone.js").status_code == 200
    assert "/static/timezone.js" in client.get(f"/join/{CODE}").text


def test_logged_in_redirects(client, db, fixed_clock):
    join(client)
    r = client.get(f"/join/{CODE}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert service.get_user_by_name(db, "가온") is not None


@pytest.mark.parametrize(
    "bad",
    [
        "가\u200b온",
        "가온\u2060",
        "\u202e가온",
        "가\n온",
        "가온\x00",
        "가온\ufe0f",
        "가온\u3164",
        "\u200b",
        "\u3164",
        "가온\u034f",
        "가온\u115f",
        "가온\u1160",
        "가온\u2800",
        "가온\uffa0",
    ],
)
def test_invisible_names_rejected(client, app, bad):
    join(client, name="가온")
    client.cookies.clear()
    r = join(client, name=bad)
    assert r.status_code == 400 and count(app) == 1


def test_repeated_spaces_collapse(client, app):
    assert join(client, name="김 가온").status_code == 303
    client.cookies.clear()
    assert join(client, name="김  가온").status_code == 400
    r = client.post(
        "/login", data={"name": "김  가온", "password": "password1"}, follow_redirects=False
    )
    assert r.status_code == 303 and COOKIE_NAME in r.cookies


@pytest.mark.parametrize("name", ["김 가온", "小明", "José", "가온🌱"])
def test_visible_names_allowed(client, name):
    assert join(client, name=name).status_code == 303
