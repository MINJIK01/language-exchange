import re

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


def test_logout_form_works(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    client.post("/logout", follow_redirects=False)
    assert client.get("/me", follow_redirects=False).status_code == 303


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


def test_no_notice_without_valid_saved(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    assert 'role="status"' not in client.get("/me").text
    assert 'role="status"' not in client.get("/me?saved=unknown").text


def options(html):
    import re

    zone_select = html.split('name="timezone"')[1].split("</select>")[0]
    return re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)</option>', zone_select)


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


def test_every_language_renders(client, db, fixed_clock):
    from app.core.i18n import LANGS

    for lang in LANGS:
        sign_in(client, db, fixed_clock, name=f"가온{lang}", lang=lang)
        assert client.get("/me").status_code == 200


def save(client, **data):
    return client.post("/me/settings", data=data, follow_redirects=False)


def test_page_shows_forms(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    html = client.get("/me").text
    for action in ("/me/settings", "/logout"):
        assert f'method="post" action="{action}"' in html
    assert 'href="/me/password"' in html
    assert 'name="current_password"' not in html
    assert '<select class="input" name="lang">' in html


def test_password_page(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    r = client.get("/me/password")
    assert r.status_code == 200
    assert 'autocomplete="current-password"' in r.text
    assert 'autocomplete="new-password"' in r.text


def test_password_page_requires_login(client):
    r = client.get("/me/password", follow_redirects=False)
    assert r.status_code == 303


def test_password_error_shown_on_password_page(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    r = client.post("/me/password", data={"current_password": "x", "new_password": "password2"})
    assert r.status_code == 400 and 'name="current_password"' in r.text
    assert r.text.index('role="alert"') < r.text.index("<form")


def test_settings_save_both_at_once(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    r = save(client, lang="zh", timezone="Asia/Tokyo")
    assert r.status_code == 303 and r.headers["location"] == "/me?saved=settings"
    saved = row(db, user["id"])
    assert (saved["lang"], saved["timezone"]) == ("zh", "Asia/Tokyo")
    page = client.get(r.headers["location"])
    assert "已保存" in page.text and '<html lang="zh-Hans">' in page.text


def test_invalid_timezone_saves_nothing(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    for bad in ("Mars/Base", "", "../etc", "America"):
        assert save(client, lang="en", timezone=bad).status_code == 400
    saved = row(db, user["id"])
    assert (saved["lang"], saved["timezone"]) == ("ko", "Asia/Seoul")


def test_invalid_language_saves_nothing(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    assert save(client, lang="fr", timezone="Asia/Tokyo").status_code == 400
    assert save(client, timezone="Asia/Tokyo").status_code == 400
    saved = row(db, user["id"])
    assert (saved["lang"], saved["timezone"]) == ("ko", "Asia/Seoul")


def test_unlisted_valid_timezone_accepted_and_shown_first(client, db, fixed_clock):
    user = sign_in(client, db, fixed_clock)
    assert save(client, lang="ko", timezone="Japan").status_code == 303
    assert row(db, user["id"])["timezone"] == "Japan"
    opts = options(client.get("/me").text)
    assert opts[0][:2] == ("Japan", " selected")


def test_language_is_select_not_buttons(client, db, fixed_clock):
    sign_in(client, db, fixed_clock, lang="zh")
    html = client.get("/me").text
    assert 'name="lang"' in html and "<button" in html
    assert "lang-btn" not in html and "aria-pressed" not in html
    assert re.findall(r'<option value="(\w+)" selected>', html.split('name="lang"')[1]) == ["zh"]


def test_old_endpoints_removed(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    assert client.post("/me/lang", data={"lang": "en"}).status_code in (404, 405)
    assert client.post("/me/timezone", data={"timezone": "Asia/Tokyo"}).status_code in (404, 405)


def test_saved_notice_after_password_change(client, db, fixed_clock):
    sign_in(client, db, fixed_clock)
    r = client.post(
        "/me/password",
        data={"current_password": "password1", "new_password": "password2"},
        follow_redirects=False,
    )
    assert r.headers["location"] == "/me?saved=password"
    assert 'role="status"' in client.get("/me?saved=password").text
