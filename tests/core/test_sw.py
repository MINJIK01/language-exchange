import json
import shutil
import subprocess
from pathlib import Path

import pytest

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


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    return subprocess.run(
        [node, "-e", script, *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def test_notification_tag_keeps_different_tasks_apart(client):
    text = client.get("/sw.js").text
    script = """
    const self = {location: {origin: 'https://app.test'}, addEventListener() {}};
    eval(process.argv[1] + '; globalThis.t = notificationTag;');
    const o = 'https://app.test';
    console.log(JSON.stringify([
      t('new_task', o + '/subjects/1/tasks/1'), t('new_task', o + '/subjects/1/tasks/2'),
      t('deadline', o + '/subjects/1/tasks/2'), t('test', o + '/'),
      t('', o + '/'), t(undefined, o + '/'),
    ]));
    """
    tags = json.loads(_node(script, text))
    assert tags == [
        "new_task:/subjects/1/tasks/1",
        "new_task:/subjects/1/tasks/2",
        "deadline",
        "test",
        "",
        "",
    ]
    assert "options.renotify = true" in text


def test_push_is_on_only_with_subscription_and_registration():
    script = (
        "const {isOn} = require(process.argv[1]);"
        "const r = [isOn({}, true), isOn({}, false), isOn(null, true), isOn(null, false)];"
        "console.log(JSON.stringify(r))"
    )
    assert json.loads(_node(script, str(ROOT / "app/core/static/push.js"))) == [
        True,
        False,
        False,
        False,
    ]


def test_push_with_foreign_or_broken_url_still_shows_one_notification(client):
    text = client.get("/sw.js").text
    script = """
    const shown = [];
    let handler;
    const self = {
      location: {origin: 'https://app.test'},
      registration: {showNotification: (title, o) => { shown.push(o); return Promise.resolve(); }},
      addEventListener(name, fn) { if (name === 'push') handler = fn; },
    };
    eval(process.argv[1]);
    for (const url of ['//evil.com/x', 'https://evil.com', 'http://[bad']) {
      const json = () => ({kind: 'new_task', url, title: 't', body: 'b'});
      handler({data: {json}, waitUntil() {}});
    }
    console.log(JSON.stringify(shown.map((o) => [o.data.url, o.tag])));
    """
    shown = json.loads(_node(script, text))
    assert shown == [["https://app.test/", "new_task:/"]] * 3
