# ruff: noqa: E501
import base64
import dataclasses
import re

import pytest

from app.main import create_app
from app.push import service as push_service

KEY = base64.urlsafe_b64encode(bytes([7]) * 32).rstrip(b"=").decode()
GOOD = {
    "endpoint": "https://fcm.googleapis.com/fcm/send/abc",
    "p256dh": "BPkey_-1",
    "auth": "authkey",
}


@pytest.fixture
def keyed_app(settings, fixed_clock):
    return create_app(dataclasses.replace(settings, vapid_private_key=KEY), clock=fixed_clock)


@pytest.fixture
def keyed(keyed_app, fixed_clock):
    from fastapi.testclient import TestClient

    from app.auth import service
    from app.core.migrate import apply_migrations

    apply_migrations(keyed_app.state.db, keyed_app.state.migrations_dir, fixed_clock)
    keyed_app.state.migrated = True
    service.create_user(keyed_app.state.db, fixed_clock, "가온", "password1")
    c = TestClient(keyed_app, raise_server_exceptions=False)
    c.post("/login", data={"name": "가온", "password": "password1"})
    return c


@pytest.fixture
def plain(login_as):
    return login_as("나래")


def test_card_has_six_switches_when_key_exists(keyed):
    html = keyed.get("/me").text
    assert 'data-push=""' in html and 'data-push-key="' in html
    assert re.search(r'<section class="card push-card"[^>]* hidden', html)
    assert 'data-push-registered="0"' in html
    kinds = re.findall(r'data-push-kind="(\w+)"', html)
    assert kinds == ["new_task", "to_review", "reviewed", "comment", "deadline", "nudge"]
    assert html.count(" checked>") == 6
    for label in ("새 할 일", "확인해 줄 것", "확인 결과", "댓글과 질문", "마감 알림", "재촉"):
        assert label in html
    assert "data-push-enable" in html and "data-push-test" in html and "data-push-disable" in html
    assert "/static/push.js" in html


def test_public_key_is_the_derived_one(keyed):
    from app.core.config import vapid_public_key

    assert f'data-push-key="{vapid_public_key(KEY)}"' in keyed.get("/me").text


def test_no_card_without_key(plain):
    html = plain.get("/me").text
    assert "data-push" not in html and "push.js" not in html
    assert "화면 설정" in html and "로그아웃" in html


def test_unusable_key_hides_the_card(settings):
    from app.push.keys import public_key

    assert public_key(dataclasses.replace(settings, vapid_private_key="x")) is None
    assert public_key(settings) is None


def test_saved_switch_is_off_and_registered_flag(keyed_app, keyed, fixed_clock):
    db = keyed_app.state.db
    uid = db.execute("SELECT id FROM users").rows[0]["id"]
    push_service.set_pref(db, uid, "comment", False)
    cookie = push_service.register(
        db, fixed_clock, uid, None, GOOD["endpoint"], "BPkey_-1", "authkey"
    )
    keyed.cookies.set(push_service.COOKIE_NAME, cookie)
    html = keyed.get("/me").text
    assert 'data-push-registered="1"' in html
    assert html.count(" checked>") == 5
    assert re.search(r'data-push-kind="comment">', html)


def test_card_text_is_in_every_language():
    from app.core.i18n import MESSAGES_DIR, load_messages

    m = load_messages(MESSAGES_DIR)
    keys = [k for k in m["ko"] if k.startswith("push.card.") or k.startswith("push.kind.")]
    keys += [k for k in m["ko"] if k.startswith(("push.result.", "push.hint."))]
    assert len(keys) == 7 + 7 + 7 + 2
    for lang in ("zh", "en"):
        assert all(k in m[lang] for k in keys)


def test_templates_have_no_literal_korean_chinese_or_english_text():
    from app.core.templating import TEMPLATE_DIRS

    han = re.compile(r"[㄰-㆏가-힯㐀-鿿]")
    for name in ("me/index.html", "home/today.html"):
        for d in TEMPLATE_DIRS:
            f = d / name
            if f.exists():
                assert not han.search(f.read_text("utf-8")), name
    me = next(d for d in TEMPLATE_DIRS if (d / "me/index.html").exists()) / "me/index.html"
    block = me.read_text("utf-8").split("{% if push %}")[1].split("{% endcall %}")[0]
    text = re.sub(r"\{\{.*?\}\}|\{%.*?%\}|<[^>]*>", "", block, flags=re.S)
    assert not re.search(r"[A-Za-z]{3,}", text)


def test_today_hint_only_with_key(keyed, plain):
    html = keyed.get("/").text
    assert "data-push-hint" in html and "알림을 켜면 새 할 일을 바로 알 수 있어요" in html
    assert re.search(r'<section class="card push-hint"[^>]* hidden', html)
    assert "data-push-hint-close" in html and "/static/push.js" in html
    assert "<svg" in html.split("data-push-hint-close")[1]
    other = plain.get("/").text
    assert "data-push" not in other and "push.js" not in other


def test_card_switch_shows_only_for_people_in_a_card_subject(keyed, keyed_app, fixed_clock):
    from app.subjects import service as subjects

    db = keyed_app.state.db
    uid = db.execute("SELECT id FROM users WHERE name = '가온'").rows[0]["id"]
    assert 'data-push-kind="card"' not in keyed.get("/me").text
    subject = subjects.create_subject(db, fixed_clock, uid, "중국어", "learn", "helper")
    assert 'data-push-kind="card"' not in keyed.get("/me").text
    db.execute("UPDATE subjects SET cards_enabled = 1 WHERE id = ?", (subject["id"],))
    html = keyed.get("/me").text
    assert re.findall(r'data-push-kind="(\w+)"', html)[-1] == "card"
    assert ">카드<" in html
    db.execute("UPDATE subjects SET archived_at = 'x' WHERE id = ?", (subject["id"],))
    assert 'data-push-kind="card"' not in keyed.get("/me").text
