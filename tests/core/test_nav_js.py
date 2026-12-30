import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS = (ROOT / "app/core/static/nav.js").read_text()


def test_nav_js_is_served_as_javascript(client):
    r = client.get("/static/nav.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["content-type"]


def test_nav_js_source():
    for word in ("location.replace", "history.back", "pageshow", "persisted", "fetch"):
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
