import re
import string

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.i18n import LANGS, MESSAGES_DIR, Ref, Translator, load_messages, pick_language
from app.core.templating import TEMPLATE_DIRS, make_templates, render
from app.subjects.service import create_subject


def test_message_files_have_the_same_keys():
    m = load_messages(MESSAGES_DIR)
    assert LANGS == ("ko", "zh", "en")
    assert set(m) == {"ko", "zh", "en"}
    assert set(m["ko"]) == set(m["zh"]) == set(m["en"])


def test_every_key_used_in_templates_exists():
    m = load_messages(MESSAGES_DIR)
    pattern = re.compile(r"""\bt\(\s*["']([^"']+)["']""")
    used = {
        k
        for d in TEMPLATE_DIRS
        for f in d.rglob("*.html")
        for k in pattern.findall(f.read_text("utf-8"))
    }
    assert used  # base.html, error.html이 키를 쓴다
    assert used <= set(m["ko"])


def test_placeholders_match_between_languages():
    m = load_messages(MESSAGES_DIR)
    formatter = string.Formatter()

    def names(text: str) -> set[str]:
        return {field for _, field, _, _ in formatter.parse(text) if field}

    for key in m["ko"]:
        assert names(m["ko"][key]) == names(m["zh"][key]) == names(m["en"][key]), key


def test_english_messages_have_no_hangul_or_han():
    m = load_messages(MESSAGES_DIR)
    foreign = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af\u3400-\u9fff]")
    for key, value in m["en"].items():
        if key in ("me.lang.ko", "me.lang.zh"):
            continue
        assert not foreign.search(value), key


@pytest.mark.parametrize(
    "header,expected",
    [
        (None, "ko"),
        ("", "ko"),
        ("*", "en"),
        ("en-US,en;q=0.9", "en"),
        ("en-US", "en"),
        ("fr-FR", "en"),
        ("ko-KR", "ko"),
        ("zh-CN", "zh"),
        ("fr-FR,en;q=0.5", "en"),
        ("fr-FR,ko;q=0.5", "ko"),
        ("zh;q=0.3,ko;q=0.9", "ko"),
        ("en;q=0,fr", "en"),
        ("zh-CN,zh;q=0.9", "zh"),
        ("zh-TW", "zh"),
        ("zh-Hant-HK", "zh"),
        ("ko-KR,ko;q=0.9,zh;q=0.8", "ko"),
        ("en;q=0.4,zh;q=0.5,ko;q=0.3", "zh"),
        ("zh;q=0,ko;q=0.1", "ko"),
    ],
)
def test_pick_language(header, expected):
    assert pick_language(header) == expected


def test_translator_formats_and_rejects_unknown_keys():
    t = Translator({"ko": {"hi": "안녕 {name}"}, "zh": {"hi": "你好 {name}"}})
    assert t.t("zh", "hi", name="가온") == "你好 가온"
    with pytest.raises(KeyError):
        t.t("ko", "nope")


def test_error_keys_the_app_factory_passes_exist_in_both_languages():
    m = load_messages(MESSAGES_DIR)
    for lang in LANGS:
        for key in (
            "error.not_found.title",
            "error.not_found.body",
            "error.server.title",
            "error.server.body",
        ):
            assert key in m[lang], (lang, key)


def _render_app() -> FastAPI:
    app = FastAPI()
    app.state.templates = make_templates(TEMPLATE_DIRS)
    app.state.translator = Translator(load_messages(MESSAGES_DIR))

    def page(request: Request):
        return render(
            request,
            "error.html",
            {"title": "error.not_found.title", "body": "error.not_found.body"},
            status_code=404,
        )

    app.add_api_route("/plain", page)

    @app.middleware("http")
    async def set_lang(request: Request, call_next):
        if request.url.path == "/stateful":
            request.state.lang = "zh"
        return await call_next(request)

    app.add_api_route("/stateful", page)
    return app


def test_render_uses_accept_language_when_state_has_no_lang():
    r = TestClient(_render_app()).get("/plain", headers={"Accept-Language": "zh-CN"})
    assert r.status_code == 404
    assert 'lang="zh-Hans"' in r.text
    assert "找不到这个页面" in r.text


def test_render_prefers_request_state_lang_over_the_header():
    r = TestClient(_render_app()).get("/stateful", headers={"Accept-Language": "ko"})
    assert 'lang="zh-Hans"' in r.text
    assert "找不到这个页面" in r.text


def test_render_defaults_to_korean_without_a_header():
    r = TestClient(_render_app()).get("/plain")
    assert r.status_code == 404
    assert 'lang="ko"' in r.text
    assert "페이지를 찾을 수 없어요" in r.text


def test_render_sets_html_lang_for_english():
    r = TestClient(_render_app()).get("/plain", headers={"Accept-Language": "fr-FR"})
    assert 'lang="en"' in r.text
    assert "Page not found" in r.text


@pytest.mark.parametrize(("lang", "html_lang"), [("ko", "ko"), ("zh", "zh-Hans"), ("en", "en")])
def test_html_lang_attribute(login_as, lang, html_lang):
    html = login_as(f"user{lang}", lang=lang).get("/me").text
    assert f'<html lang="{html_lang}">' in html


FOREIGN = re.compile(r"[ᄀ-ᇿ㄰-㆏가-힯㐀-鿿]")


def _strip_language_names(html: str) -> str:
    return html.replace("한국어", "").replace("中文(简体)", "").replace("中文", "")


def test_main_screens_in_english_have_no_hangul_or_han(client, login_as, db, fixed_clock):
    headers = {"Accept-Language": "fr-FR"}
    for path, status in (("/login", 200), ("/join/test-invite", 200), ("/join/nope", 404)):
        r = client.get(path, headers=headers)
        assert r.status_code == status, path
        assert not FOREIGN.search(_strip_language_names(r.text)), path

    me = login_as("Gaon", lang="en")
    uid = db.execute("SELECT id FROM users WHERE name = 'Gaon'").rows[0]["id"]
    sid = create_subject(db, fixed_clock, uid, "Math", "solo")["id"]
    tid = db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
        " VALUES (?, ?, 'Drill', '2026-11-04', '2026-10-01') RETURNING id",
        (sid, uid),
    ).rows[0]["id"]
    db.execute(
        "INSERT INTO task_assignments (task_id, user_id, status) VALUES (?, ?, 'todo')",
        (tid, uid),
    )
    paths = [
        ("/", 200),
        ("/subjects", 200),
        ("/subjects/new", 200),
        (f"/subjects/{sid}", 200),
        (f"/subjects/{sid}/manage", 200),
        (f"/subjects/{sid}/tasks/new", 200),
        (f"/subjects/{sid}/tasks/{tid}", 200),
        ("/tasks", 200),
        ("/me", 200),
        ("/no-such-page", 404),
    ]
    for path, status in paths:
        r = me.get(path)
        assert r.status_code == status, path
        assert not FOREIGN.search(_strip_language_names(r.text)), path
    assert "Due Wed" in me.get(f"/subjects/{sid}/tasks/{tid}").text


def test_english_labels_follow_the_agreed_wording():
    en = load_messages(MESSAGES_DIR)["en"]
    assert en["subjects.kind.learn"] == "Learning"
    assert en["subjects.kind.solo"] == "Self-study"
    assert "Together" in en["subjects.kind.hint"]
    assert "Learning:" in en["subjects.kind.hint"] and "Self-study:" in en["subjects.kind.hint"]
    assert en["subjects.new.role_label"] == "My role (for Learning)"
    assert en["tasks.tag.redo"] == en["tasks.review.redo"] == "Try again"
    assert en["tasks.review.by_redo"] == "{name} asked for another try on {when}."
    assert en["tasks.review.reason"] == "Why it needs another try"


def test_role_names_are_student():
    m = load_messages(MESSAGES_DIR)
    assert m["ko"]["subjects.role.learner"] == "학생"
    assert m["zh"]["subjects.role.learner"] == "学生"
    assert m["en"]["subjects.role.learner"] == "Student"


def test_role_text_and_month_day():
    from datetime import date

    from app.subjects.routes import role_text

    tr = Translator(load_messages(MESSAGES_DIR))

    def t(key, **kw):
        return tr.t("ko", key, **kw)

    assert role_text(t, "learn", "learner") == "배우기 · 학생"
    assert role_text(t, "together", "learner") == ""
    assert role_text(t, "together", "helper") == ""
    assert t("date.month_day", month=Ref("date.month.m12"), day=date(2026, 12, 29).day) == (
        "12월 29일"
    )
