# ruff: noqa: E501
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS = (ROOT / "app/core/static/nav.js").read_text()


def test_nav_js_is_served_as_javascript(client):
    r = client.get("/static/nav.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]


def test_nav_js_source():
    for word in ("location.replace", "history.go", "pageshow", "persisted", "fetch"):
        assert word in JS
    assert not re.search(r"https?://|//cdn", JS)


def test_pages_load_nav_js(client):
    assert '<script src="/static/nav.js" defer></script>' in client.get("/login").text
    assert "/static/nav.js" in client.get("/no-such-page").text


def test_only_password_forms_are_skipped():
    for path in (ROOT / "app").rglob("*.html"):
        for form in re.findall(r"<form\b.*?</form>", path.read_text(), re.S):
            has_pw = 'type="password"' in form
            assert ("data-nav-skip" in form.split(">")[0]) == has_pw, path


def test_saved_pages_reload_when_returned_to():
    assert "sessionStorage" in JS and "location.reload" in JS and "back_forward" in JS
    assert "navSaved" not in JS and "history.back" not in JS


HARNESS = r"""
const fs = require("fs");
const cfg = JSON.parse(process.argv[2]);
const log = [];
const store = Object.assign({}, cfg.storage);
const handlers = {};
const loc = new URL(cfg.here);
const location = {
  get href() { return loc.href; }, get origin() { return loc.origin; },
  get pathname() { return loc.pathname; },
  replace: (u) => log.push(["replace", u]), reload: () => log.push(["reload"]),
};
const win = { location, fetch: () => {}, addEventListener: (n, f) => (handlers[n] = f) };
if (cfg.entries) {
  win.navigation = { entries: () => cfg.entries.map((url) => ({ url })), currentEntry: { index: cfg.entries.length - 1 } };
}
win.URLSearchParams = URLSearchParams; win.FormData = function () {};
global.window = win; global.location = location; global.URL = URL; global.URLSearchParams = URLSearchParams;
global.FormData = function () {};
global.history = { go: (n) => log.push(["go", n]), replaceState() {} };
global.sessionStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = v; }, removeItem: (k) => { delete store[k]; },
};
global.performance = { getEntriesByType: () => (cfg.navType ? [{ type: cfg.navType }] : []) };
global.requestAnimationFrame = () => {};
global.document = { readyState: "complete", addEventListener: (n, f) => (handlers["d" + n] = f) };
vm = require("vm");
vm.runInThisContext(fs.readFileSync(cfg.js, "utf8"));
if (cfg.click) {
  const a = { href: cfg.click, target: "", hasAttribute: () => false, getAttribute: () => cfg.click, closest: (s) => (s === ".bottom-nav" ? a : null) };
  handlers.dclick({ target: { closest: () => a }, defaultPrevented: false, button: 0, preventDefault() {} });
}
if (cfg.pageshow) handlers.pageshow({ persisted: !!cfg.persisted });
if (cfg.submit) {
  global.fetch = (u) => { log.push(["fetch", u]); return Promise.resolve({ redirected: true, url: cfg.submit.resUrl }); };
  const form = {
    method: "post", target: "", enctype: "application/x-www-form-urlencoded", dataset: {},
    matches: () => true, hasAttribute: () => false,
    querySelector: (s) => (s === "[formaction]" && cfg.submit.hasFormaction ? {} : null),
    querySelectorAll: () => ({ forEach() {} }),
    getAttribute: (n) => (n === "action" ? cfg.submit.action : n === "data-nav-hash" ? cfg.submit.hash || null : null),
  };
  const submitter = cfg.submit.submitter
    ? { name: "", value: "", getAttribute: (n) => (n === "formaction" ? cfg.submit.submitter.formaction || null : null) }
    : undefined;
  handlers.dsubmit({ target: form, submitter, defaultPrevented: false, preventDefault() { log.push(["prevent"]); } });
}
setTimeout(() => console.log(JSON.stringify({ log, store })), 20);
"""


def run_nav(**cfg):
    import json
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    cfg.setdefault("here", "http://t/subjects/1/tasks/2")
    cfg["js"] = str(ROOT / "app/core/static/nav.js")
    out = subprocess.run(
        [node, "-e", HARNESS, "x", json.dumps(cfg)], capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout)


def test_go_returns_to_nearest_earlier_entry():
    entries = [
        "http://t/subjects/1",
        "http://t/subjects/1/tasks/2?x=1",
        "http://t/subjects/1",
        "http://t/subjects/1/tasks/2",
    ]
    r = run_nav(entries=entries, click="http://t/subjects/1?saved=1")
    assert r["log"] == [["go", -1]]
    assert r["store"]["navResult"] == "http://t/subjects/1?saved=1"
    r = run_nav(
        entries=["http://t/subjects/1", "http://t/a", "http://t/b", "http://t/subjects/1/tasks/2"],
        click="http://t/subjects/1",
    )
    assert r["log"] == [["go", -3]]


def test_go_ignores_saved_and_next_but_not_page():
    entries = ["http://t/subjects?page=2", "http://t/subjects/1/tasks/2"]
    assert run_nav(entries=entries, click="http://t/subjects?page=2&saved=1&next=/x")["log"] == [
        ["go", -1]
    ]
    assert run_nav(entries=entries, click="http://t/subjects?page=3")["log"] == [
        ["replace", "http://t/subjects?page=3"]
    ]


def test_go_replaces_when_not_in_history_or_no_navigation():
    entries = ["http://t/", "http://t/subjects/1/tasks/2"]
    assert run_nav(entries=entries, click="http://t/me")["log"] == [["replace", "http://t/me"]]
    assert run_nav(click="http://t/")["log"] == [["replace", "http://t/"]]
    assert run_nav(entries=entries, click="http://t/")["log"] == [["go", -1]]


def test_pageshow_applies_result_or_reloads():
    here = "http://t/subjects/1"
    r = run_nav(here=here, pageshow=True, storage={"navResult": here + "?saved=1"})
    assert r["log"] == [["replace", here + "?saved=1"]]
    assert "navResult" not in r["store"]
    r = run_nav(here=here, pageshow=True, persisted=True, storage={"navResult": "http://t/other"})
    assert r["log"] == [["reload"]] and "navResult" not in r["store"]
    r = run_nav(here=here, pageshow=True, navType="back_forward")
    assert r["log"] == [["reload"]]
    assert run_nav(here=here, pageshow=True, navType="navigate")["log"] == []


def test_main_screens_load_nav_js(login_as, db, fixed_clock):
    from datetime import date

    from app.subjects import service
    from app.tasks.service import create_task
    from tests.subjects.test_exposure import uid

    c = login_as("가온")
    me = uid(db, "가온")
    sid = service.create_subject(db, fixed_clock, me, "수학", "learn", "helper")["id"]
    task = create_task(db, fixed_clock, me, sid, "숙제", "", date(2026, 11, 10))
    task_path = f"/subjects/{sid}/tasks/{task['id']}"
    for path in ("/", "/subjects", "/me", f"/subjects/{sid}", task_path):
        r = c.get(path)
        assert r.status_code == 200, path
        assert "/static/nav.js" in r.text, path


def test_saved_query_is_cleared_but_other_queries_kept():
    assert "history.replaceState" in JS
    assert 'searchParams.delete("saved")' in JS
    assert "location.search = " not in JS


def test_form_hash_is_restored_and_hash_only_change_reloads():
    here = "http://t/subjects/1/tasks/2"
    r = run_nav(
        here=here,
        submit={"action": here + "/comments", "resUrl": here, "hash": "comments"},
    )
    assert r["log"] == [
        ["prevent"],
        ["fetch", here + "/comments"],
        ["replace", here + "#comments"],
        ["reload"],
    ]


def test_form_without_hash_goes_to_response_url():
    r = run_nav(
        here="http://t/subjects/1/tasks/2",
        submit={"action": "http://t/x", "resUrl": "http://t/subjects/1?saved=1"},
    )
    assert r["log"] == [
        ["prevent"],
        ["fetch", "http://t/x"],
        ["replace", "http://t/subjects/1?saved=1"],
    ]


def _fetched(**submit):
    r = run_nav(submit={"resUrl": "http://t/done", **submit})
    return [x[1] for x in r["log"] if x[0] == "fetch"], ["prevent"] in r["log"]


def test_submit_uses_formaction_of_pressed_button():
    fetched, _ = _fetched(
        action="http://t/approve", hasFormaction=True, submitter={"formaction": "/redo"}
    )
    assert fetched == ["http://t/redo"]


def test_submit_uses_form_action_without_formaction_or_button():
    fetched, _ = _fetched(action="http://t/approve", hasFormaction=True, submitter={})
    assert fetched == ["http://t/approve"]
    fetched, _ = _fetched(action="http://t/approve")
    assert fetched == ["http://t/approve"]


def test_submit_without_submitter_leaves_formaction_form_to_browser():
    fetched, prevented = _fetched(action="http://t/approve", hasFormaction=True)
    assert fetched == [] and not prevented


def test_submit_with_other_origin_formaction_is_not_intercepted():
    fetched, prevented = _fetched(
        action="http://t/approve",
        hasFormaction=True,
        submitter={"formaction": "http://evil/redo"},
    )
    assert fetched == [] and not prevented


def test_formaction_is_only_used_in_submission_cards():
    users = {
        p.relative_to(ROOT).as_posix()
        for p in (ROOT / "app").rglob("*.html")
        if "formaction" in p.read_text()
    }
    assert users == {"app/tasks/templates/tasks/_submission_cards.html"}
    html = (ROOT / "app/tasks/templates/tasks/_submission_cards.html").read_text()
    assert html.count("formaction=") == 2
    assert all(
        b.split(">")[0].count('type="submit"')
        for b in re.findall(r"<button[^>]*formaction=[^>]*>", html)
    )
