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
