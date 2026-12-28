from datetime import timedelta

import pytest

from app.auth import service
from app.auth.session import COOKIE_NAME


@pytest.fixture
def user(db, fixed_clock):
    return service.create_user(db, fixed_clock, "가온", "password1")


def login(client, name="가온", password="password1", **extra):
    return client.post(
        "/login", data={"name": name, "password": password, **extra}, follow_redirects=False
    )


def test_login_success(client, user):
    r = login(client)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert COOKIE_NAME in r.cookies


def test_same_error_for_unknown_and_wrong(client, user):
    a = login(client, name="없음")
    b = login(client, password="wrong-password")
    assert a.status_code == b.status_code == 400
    assert COOKIE_NAME not in a.cookies
    from app.core.i18n import MESSAGES_DIR, load_messages

    msg = load_messages(MESSAGES_DIR)["ko"]["auth.login.failed"]
    assert msg in a.text and msg in b.text


def test_unknown_name_verifies_dummy_hash(client, user, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "verify_password", lambda h, p: calls.append(h) or False)
    login(client, name="없음")
    assert len(calls) == 1


def test_lockout_and_expiry(client, user, fixed_clock):
    for _ in range(5):
        login(client, password="bad-password")
    r = login(client)
    assert r.status_code == 429 and COOKIE_NAME not in r.cookies
    fixed_clock.advance(timedelta(minutes=14, seconds=59))
    assert login(client).status_code == 429
    fixed_clock.advance(timedelta(seconds=1))
    assert login(client).status_code == 303


def test_unknown_name_locks(client, fixed_clock):
    for _ in range(5):
        login(client, name="없음")
    r = login(client, name="없음")
    assert r.status_code == 429


def test_success_clears_failures(client, user):
    for _ in range(4):
        login(client, password="bad-password")
    assert login(client).status_code == 303
    client.cookies.clear()
    for _ in range(4):
        login(client, password="bad-password")
    assert login(client).status_code == 303


def test_logout(client, user):
    login(client)
    r = client.post("/logout", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert 'session=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]
    assert client.get("/logout").status_code == 405


def test_next_handling(client, user):
    assert login(client, next="//evil.com").headers["location"] == "/"
    client.cookies.clear()
    assert login(client, next="/me").headers["location"] == "/me"


def test_login_page_redirects_when_logged_in(client, user):
    assert client.get("/login").status_code == 200
    login(client)
    r = client.get("/login", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


def _padded(i):
    return " " * 50 + "가온" + " " * 48 + f"x{i}"


def test_overlong_name_never_logs_in(client, user):
    for i in range(40):
        assert login(client, name=_padded(i), password="bad-password").status_code != 303
    assert login(client, name=_padded(99)).status_code != 303
    assert COOKIE_NAME not in client.cookies


def test_overlong_name_does_not_bypass_locked_user(client, user):
    for _ in range(5):
        login(client, password="bad-password")
    r = login(client, name=_padded(0))
    assert r.status_code != 303 and COOKIE_NAME not in r.cookies
    assert login(client).status_code == 429


def test_overlong_name_is_treated_as_unknown(client, user, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "verify_password", lambda h, p: calls.append(h) or True)
    r = login(client, name="가" * 21)
    assert r.status_code == 400 and len(calls) == 1
    assert calls[0] == service._dummy_password_hash()


def test_name_variants_share_lockout(client, user):
    import unicodedata

    variants = ["가온", " 가온 ", unicodedata.normalize("NFD", "가온"), "가온", " 가온"]
    for v in variants:
        login(client, name=v, password="bad-password")
    assert login(client).status_code == 429
