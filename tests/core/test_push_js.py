# ruff: noqa: E501
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
JS = ROOT / "app/core/static/push.js"
CSS = (ROOT / "app/core/static/style.css").read_text()


def node(script, *args):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node 없음")
    return subprocess.run(
        [exe, "-e", script, *args], capture_output=True, text=True, check=True
    ).stdout.strip()


HARNESS = r"""
const cfg = JSON.parse(process.argv[2]);
const log = [];
class El {
  constructor(attrs = {}) { this.attrs = attrs; this.hidden = "hidden" in attrs; this.handlers = {}; this.disabled = false; this.kids = {}; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(n, f) { this.handlers[n] = f; }
  querySelectorAll(sel) { return this.kids[sel] || []; }
}
const card = cfg.card ? new El({ "data-push-key": "AAAA", "data-push-registered": cfg.registered ? "1" : "0", "data-push-state": "off", hidden: "" }) : null;
const hint = cfg.hint ? new El({ "data-push-key": "AAAA", "data-push-registered": cfg.registered ? "1" : "0", hidden: "" }) : null;
const close = new El();
if (hint) hint.kids["[data-push-hint-close]"] = [close];
const form = new El({ action: "/logout" });
form.requestSubmit = () => log.push("requestSubmit");
form.submit = () => log.push("submit");
global.document = {
  querySelector: (s) => (s === "[data-push]" ? card : s === "[data-push-hint]" ? hint : null),
  querySelectorAll: (s) => (s === 'form[action="/logout"]' ? [form] : []),
};
const store = Object.assign({}, cfg.storage);
global.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } };
const sub = { unsubscribe: () => Promise.resolve(true), toJSON: () => ({}) };
const nav = { userAgent: cfg.ua || "", maxTouchPoints: cfg.touch || 0, standalone: cfg.standalone };
if (cfg.supported) {
  nav.serviceWorker = { getRegistration: () => Promise.resolve({ pushManager: { getSubscription: () => Promise.resolve(cfg.subscribed ? sub : null) } }) };
  global.window = { PushManager: function () {}, matchMedia: () => ({ matches: false }) };
  global.Notification = { permission: cfg.permission || "default" };
} else {
  global.window = { matchMedia: () => ({ matches: !!cfg.displayStandalone }) };
}
Object.defineProperty(global, "navigator", { value: nav, configurable: true });
global.fetch = () => Promise.resolve({ ok: true });
global.window.localStorage = global.localStorage;
require(process.argv[1]);
setTimeout(() => {
  if (cfg.submit) {
    form.handlers.submit({ preventDefault: () => log.push("prevented") });
    form.attrs["data-push-done"] = form.attrs["data-push-done"];
  }
  setTimeout(() => {
    if (cfg.closeHint) close.handlers.click();
    let again = null;
    if (cfg.submit) again = form.handlers.submit({ preventDefault: () => log.push("prevented-again") });
    console.log(JSON.stringify({
      state: card && card.attrs["data-push-state"], cardHidden: card && card.hidden,
      hintHidden: hint && hint.hidden, log, store,
    }));
  }, 1300);
}, 50);
"""


def run(**cfg):
    return json.loads(node(HARNESS, str(JS), json.dumps(cfg)))


IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit Safari"
IPAD = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit Safari"


def test_needs_home_screen_helper():
    script = """
    const {needsHomeScreen: f} = require(process.argv[1]);
    const no = () => ({matches: false}), yes = () => ({matches: true});
    console.log(JSON.stringify([
      f({userAgent: process.argv[2]}, no),
      f({userAgent: process.argv[2], standalone: true}, no),
      f({userAgent: process.argv[2]}, yes),
      f({userAgent: process.argv[3], maxTouchPoints: 5}, no),
      f({userAgent: process.argv[3], maxTouchPoints: 0}, no),
      f({userAgent: 'Mozilla/5.0 (Linux; Android 14)'}, no),
    ]));
    """
    out = json.loads(node(script, str(JS), IPHONE, IPAD))
    assert out == [True, False, False, True, False, False]


def test_iphone_tab_shows_home_screen_guide():
    r = run(card=True, ua=IPHONE)
    assert r["state"] == "ios" and r["cardHidden"] is False


def test_installed_iphone_app_and_other_unsupported_hide_the_card():
    assert run(card=True, ua=IPHONE, standalone=True)["cardHidden"] is True
    assert run(card=True, ua=IPHONE, displayStandalone=True)["state"] == "unsupported"
    r = run(card=True, ua="Mozilla/5.0 (X11; Linux x86_64) Firefox")
    assert r["state"] == "unsupported" and r["cardHidden"] is True


def test_blocked_is_shown_when_the_screen_opens():
    r = run(card=True, supported=True, permission="denied")
    assert r["state"] == "denied" and r["cardHidden"] is False


def test_off_on_states():
    assert run(card=True, supported=True)["state"] == "off"
    on = run(card=True, supported=True, subscribed=True, registered=True, permission="granted")
    assert on["state"] == "on"
    assert run(card=True, supported=True, subscribed=True, registered=False)["state"] == "off"


def test_hint_shows_only_when_off_and_not_closed():
    assert run(hint=True, supported=True)["hintHidden"] is False
    assert run(hint=True, supported=True, storage={"pushHintClosed": "1"})["hintHidden"] is True
    assert run(hint=True, supported=True, permission="denied")["hintHidden"] is True
    assert run(hint=True, ua=IPHONE)["hintHidden"] is True
    on = run(hint=True, supported=True, subscribed=True, registered=True, permission="granted")
    assert on["hintHidden"] is True


def test_closing_the_hint_remembers_it():
    r = run(hint=True, supported=True, closeHint=True)
    assert r["hintHidden"] is True and r["store"]["pushHintClosed"] == "1"


def test_logout_uses_request_submit_once():
    r = run(card=True, supported=True, submit=True)
    assert r["log"] == ["prevented", "requestSubmit"]


def test_logout_goes_through_nav_js_so_history_does_not_grow():
    # nav.js catches the submit event that requestSubmit fires and replaces the history entry;
    # form.submit() skips that event.
    js = JS.read_text()
    assert "requestSubmit" in js
    assert not re.search(r"\n\s*form\.submit\(\);", js)
    nav = (ROOT / "app/core/static/nav.js").read_text()
    assert 'addEventListener("submit"' in nav and "location.replace" in nav


def test_push_js_locks_buttons_and_shows_slow_text():
    js = JS.read_text()
    assert "SLOW_MS = 3000" in js and "data-push-slow" in js and "b.disabled = true" in js
    assert "enable_failed" in js and "test_failed" in js and "too_many" in js
    for name in ("slow", "sent", "too_many", "test_failed"):
        assert f"push-msg-{name.replace('_', '-')}" in CSS or f'data-push-msg="{name}"' in CSS


def test_state_and_result_are_separate_in_css():
    assert '.push-card[data-push-state="on"] .push-on' in CSS
    assert '.push-card[data-push-result="sent"] [data-push-msg="sent"]' in CSS
