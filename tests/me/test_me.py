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
    r = client.post("/me/lang", data={"lang": "fr"}, follow_redirects=False)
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


def options(html):
    import re

    return re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)</option>', html)


def test_timezone_is_select_with_current_selected(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    html = client.get("/me").text
    assert 'type="text" name="timezone"' not in html
    assert '<select class="input" name="timezone">' in html
    assert [v for v, sel, _ in options(html) if sel] == ["Asia/Seoul"]


def test_timezone_options_shape(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    html = client.get("/me").text
    values = [v for v, _, _ in options(html)]
    assert not any(v.startswith(("Etc/", "SystemV/")) for v in values)
    assert "Japan" not in values and "UTC" not in values
    labels = {v: label for v, _, label in options(html)}
    assert "America/Argentina/Buenos_Aires" in labels
    assert "_" not in labels["America/Argentina/Buenos_Aires"]
    assert "New York" not in html
    now = fixed_clock.now().astimezone(__import__("zoneinfo").ZoneInfo("Asia/Tokyo"))
    assert labels["Asia/Tokyo"] == f"도쿄 (지금 {now:%H:%M})"
    assert values[:13] == [
        "Asia/Seoul",
        "Asia/Shanghai",
        "Asia/Tokyo",
        "Asia/Hong_Kong",
        "Asia/Taipei",
        "Asia/Singapore",
        "Asia/Bangkok",
        "Asia/Ho_Chi_Minh",
        "Australia/Sydney",
        "Europe/London",
        "Europe/Paris",
        "America/New_York",
        "America/Los_Angeles",
    ]


def test_zh_city_names(client, db, fixed_clock):
    sign_in(client, db, fixed_clock, lang="zh")
    assert "首尔 (现在" in client.get("/me").text


def test_timezone_choice_saved(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    r = client.post("/me/timezone", data={"timezone": "Asia/Tokyo"}, follow_redirects=False)
    assert r.status_code == 303
    assert row(db, user["id"])["timezone"] == "Asia/Tokyo"


def test_unlisted_valid_timezone_accepted_and_shown_first(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    r = client.post("/me/timezone", data={"timezone": "Japan"}, follow_redirects=False)
    assert r.status_code == 303
    assert row(db, user["id"])["timezone"] == "Japan"
    opts = options(client.get("/me").text)
    assert opts[0][:2] == ("Japan", " selected")
    assert [o for o in opts if o[1]] == [opts[0]]
    client.post("/me/timezone", data={"timezone": opts[0][0]}, follow_redirects=False)
    assert row(db, user["id"])["timezone"] == "Japan"


def test_language_buttons(client, db, fixed_clock):
    import re

    from app.core.i18n import LANGS

    sign_in(client, db, fixed_clock, lang="zh")
    html = client.get("/me").text
    buttons = re.findall(r"<button[^>]*name=\"lang\"[^>]*>", html)
    assert len(buttons) == len(LANGS)
    assert all('type="submit"' in b for b in buttons)
    pressed = [b for b in buttons if 'aria-pressed="true"' in b]
    assert len(pressed) == 1 and 'value="zh"' in pressed[0]
    assert "<select" in html and 'name="lang"' not in html.split("<select")[1].split("</select>")[0]


def test_every_language_renders(client, db, fixed_clock):
    from app.core.i18n import LANGS

    for lang in LANGS:
        sign_in(client, db, fixed_clock, name=f"가온{lang}", lang=lang)
        assert client.get("/me").status_code == 200


def test_english_button_saves_en(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    assert ">English</button>" in client.get("/me").text
    r = client.post("/me/lang", data={"lang": "en"}, follow_redirects=False)
    assert r.status_code == 303
    assert row(db, user["id"])["lang"] == "en"
    page = client.get("/me").text
    assert '<html lang="en">' in page
    assert "Log out" in page
