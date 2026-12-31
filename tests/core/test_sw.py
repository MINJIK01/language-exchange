from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_sw_is_javascript_and_never_cached(client):
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]
    assert r.headers["cache-control"] == "no-cache"


def test_sw_has_no_fetch_handler_or_cache(client):
    text = client.get("/sw.js").text
    assert 'addEventListener("fetch"' not in text
    assert "onfetch" not in text
    assert "caches" not in text


def test_sw_default_text_and_same_origin_check(client):
    text = client.get("/sw.js").text
    assert "__DEFAULT_BODY__" not in text
    for phrase in ("새 소식이 있어요", "You have news", "有新消息"):
        assert phrase in text
    assert "self.location.origin" in text
    assert "url.origin !== self.location.origin" in text
    assert "return url.href;" in text
    assert "url.pathname" not in text
    assert ".catch(() => self.clients.openWindow(target))" in text
    assert "showNotification" in text and "openWindow" in text


def test_push_script_is_static_and_local():
    js = (ROOT / "app/core/static/push.js").read_text()
    for word in ("/push/devices", "/push/prefs", "/push/test", "subscribe", "unsubscribe"):
        assert word in js
    assert "http://" not in js and "https://" not in js


def test_tasks_without_login_goes_to_login_with_next(client):
    r = client.get("/tasks?x=1", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login?next=%2Ftasks%3Fx%3D1"
