import json
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "app" / "core" / "static"


def test_anonymous_redirects_to_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=%2F"


def test_greeting_ko(login_as):
    r = login_as().get("/")
    assert r.status_code == 200
    assert "가온님, 안녕하세요" in r.text and "아직 과목이 없어요" in r.text
    assert "같이 공부" in r.text


def test_greeting_zh(login_as):
    r = login_as(lang="zh").get("/")
    assert "还没有科目" in r.text and "아직 과목이 없어요" not in r.text
    assert "一起学" in r.text


def test_no_external_resources(login_as):
    client = login_as()
    for page in (client.get("/"), client.get("/login")):
        html = page.text.lower()
        assert "unpkg" not in html and "htmx" not in html
        assert not re.search(r"<(script|link)[^>]+(src|href)=[\"']?(https?:)?//", html)


def test_page_meta_and_manifest_link(client):
    html = client.get("/login").text
    assert 'rel="manifest" href="/static/manifest.webmanifest"' in html
    assert 'name="viewport"' in html and 'name="theme-color"' in html
    assert 'rel="apple-touch-icon"' in html


def test_nav_only_when_signed_in(client, login_as):
    assert "bottom-nav" not in client.get("/login").text
    assert "bottom-nav" not in client.get("/join/test-invite").text
    html = login_as().get("/").text
    assert 'class="bottom-nav"' in html
    assert 'href="/"' in html and 'href="/me"' in html
    nav = html[html.index('class="bottom-nav"') : html.index("</nav>")]
    assert nav.count("<svg") == 3 and nav.count('aria-hidden="true"') == 3
    assert nav.count('aria-current="page"') == 1
    assert 'href="/" aria-current="page"' in nav


def test_error_home_link_is_button(client):
    assert 'class="btn" href="/"' in client.get("/join/nope").text


def test_manifest_served_and_icons_exist(client):
    r = client.get("/static/manifest.webmanifest")
    assert r.status_code == 200
    data = json.loads(r.text)
    assert data["icons"]
    for icon in data["icons"]:
        assert icon["src"].startswith("/static/")
        assert (STATIC / icon["src"].removeprefix("/static/")).is_file()


def test_stylesheet_defines_variables_and_classes():
    css = (STATIC / "style.css").read_text()
    root = css[css.index(":root") : css.index("}", css.index(":root"))].lower()
    for color in (
        "#0f6e56 #ffffff #e1f5ee #085041 #e6f1fb #0c447c #faeeda #633806 #fcebeb #791f1f "
        "#efefef #444444"
    ).split():
        assert color in root
    for cls in (".btn", ".input", ".tag", ".list-row", ".bottom-nav"):
        assert cls in css


def test_login_as_two_users(login_as):
    a = login_as("가온")
    b = login_as("나래")
    assert "가온님, 안녕하세요" in a.get("/").text
    assert "나래님, 안녕하세요" in b.get("/").text
