import json
import re
from pathlib import Path

from app.subjects.service import create_subject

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
    assert 'href="/subjects"' in nav


def test_no_subjects_shows_create_button(login_as):
    html = login_as().get("/").text
    assert 'href="/subjects/new"' in html and "과목 만들기" in html
    html = login_as("나래", lang="zh").get("/").text
    assert 'href="/subjects/new"' in html and "创建科目" in html


def test_with_subject_shows_nothing_today(login_as, db, fixed_clock):
    client = login_as()
    uid = db.execute("SELECT id FROM users WHERE name = ?", ("가온",)).rows[0]["id"]
    create_subject(db, fixed_clock, uid, "수학", "solo")
    html = client.get("/").text
    main = html[: html.index("bottom-nav")]
    assert "오늘 할 일이 없어요" in main and 'href="/subjects"' in main
    assert 'href="/subjects/new"' not in html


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


def _explain_world(login_as, db, clock, kind="learn", n=6):
    from app.cards import service as cards
    from app.subjects import members, service
    from tests.cards.test_settings import uid

    teacher = login_as("가온")
    student = login_as("나래")
    t, s = uid(db, "가온"), uid(db, "나래")
    sub = service.create_subject(db, clock, t, "중국어", kind, "helper", cards_enabled=True)
    members.add_member(db, clock, sub["id"], s, "learner")
    for i in range(n):
        cards.add_card(db, clock, sub["id"], s, f"단어{i}")
    return teacher, student, sub["id"], t, s


def test_explain_group_teacher_sees_all_and_folds(login_as, db, fixed_clock):
    teacher, student, sid, *_ = _explain_world(login_as, db, fixed_clock)
    text = teacher.get("/").text
    assert "설명해 줄 것" in text and "나래 · 중국어" in text
    # six rows plus the aria-hidden peeking copy of the fifth
    assert text.count("card-front") == 7 and "외 1장" not in text and "peek-more" in text
    assert text.index("단어0") < text.index("단어4") < text.index("단어5")
    assert "설명해 줄 것" not in student.get("/").text


def test_explain_group_together_and_filled_and_archived(login_as, db, fixed_clock):
    from app.cards import service as cards

    teacher, student, sid, t, s = _explain_world(login_as, db, fixed_clock, "together", 2)
    assert "단어1" in teacher.get("/").text and "단어1" not in student.get("/").text
    cards.fill_card(db, fixed_clock, sid, 1, t, "뜻")
    assert "단어0" not in teacher.get("/").text
    db.execute("UPDATE subjects SET archived_at = '2026-01-01' WHERE id = ?", (sid,))
    assert "설명해 줄 것" not in teacher.get("/").text


def test_explain_group_off_subject_and_no_teacher(login_as, db, fixed_clock):
    teacher, student, sid, t, s = _explain_world(login_as, db, fixed_clock, n=1)
    db.execute("UPDATE subject_members SET left_at = '2026-01-01' WHERE user_id = ?", (t,))
    assert "단어0" not in student.get("/").text
    db.execute("UPDATE subject_members SET left_at = NULL")
    db.execute("UPDATE subjects SET cards_enabled = 0")
    assert "설명해 줄 것" not in teacher.get("/").text


def test_explain_query_count_is_flat(login_as, db, fixed_clock, app):
    from app.cards import service as cards

    teacher, _, sid, _, s = _explain_world(login_as, db, fixed_clock, n=1)

    def count():
        n = 0
        original = app.state.db.execute

        def counting(*a, **k):
            nonlocal n
            n += 1
            return original(*a, **k)

        app.state.db.execute = counting
        try:
            teacher.get("/")
        finally:
            app.state.db.execute = original
        return n

    few = count()
    for i in range(20):
        cards.add_card(db, fixed_clock, sid, s, f"more{i}")
    assert count() == few


def test_explain_rows_have_lang_and_hide_reading_when_off(login_as, db, fixed_clock):
    from app.subjects import service

    teacher, _, sid, *_ = _explain_world(login_as, db, fixed_clock, n=0)
    from app.cards import service as cards
    from tests.cards.test_settings import uid

    cards.add_card(db, fixed_clock, sid, uid(db, "나래"), "慢慢来")
    service.set_cards(db, sid, True, "pinyin")
    text = teacher.get("/").text
    assert 'lang="zh-Hans">慢慢来' in text and "màn màn lái" in text
    service.set_cards(db, sid, True, None)
    assert "màn màn lái" not in teacher.get("/").text


def test_explain_reads_all_rows_and_total(db, fixed_clock, login_as):
    from app.cards import service as cards

    _, _, _, t, _ = _explain_world(login_as, db, fixed_clock, n=9)
    found = cards.cards_to_explain_today(db, t)
    assert (len(found.shown), found.total) == (9, 9)


def test_explain_nine_cards_fold_with_peek(login_as, db, fixed_clock):
    teacher, *_ = _explain_world(login_as, db, fixed_clock, n=9)
    assert "peek-more" in teacher.get("/").text


def test_week_folds_others_and_teacher_only_sees_all(login_as, db, fixed_clock):
    from app.subjects import members
    from tests.cards.test_settings import uid
    from tests.tasks.test_lists import add_task

    teacher = login_as("가온")
    learner = login_as("나래")
    login_as("다솜")
    t = uid(db, "가온")
    sub = create_subject(db, fixed_clock, t, "수학", "learn", "helper")
    for name in ("나래", "다솜"):
        members.add_member(db, fixed_clock, sub["id"], uid(db, name), "learner")
        add_task(db, sub["id"], f"풀이{name}", "2026-11-03", user=name)
    text = learner.get("/").text
    fold = text.split('class="week-more"')[1].split("</details>")[0]
    assert "모두 보기" in fold and "다솜" in fold.split("</summary>")[1]
    assert "다솜" not in fold.split("</summary>")[0]
    text = teacher.get("/").text
    assert 'class="week-more"' not in text and "다솜" in text and "나래" in text
