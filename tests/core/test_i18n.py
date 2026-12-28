import re
import string

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.i18n import MESSAGES_DIR, Translator, load_messages, pick_language
from app.core.templating import TEMPLATE_DIRS, make_templates, render


def test_message_files_have_the_same_keys():
    m = load_messages(MESSAGES_DIR)
    assert set(m) == {"ko", "zh"}
    assert set(m["ko"]) == set(m["zh"])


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
        assert names(m["ko"][key]) == names(m["zh"][key]), key


@pytest.mark.parametrize(
    "header,expected",
    [
        (None, "ko"),
        ("", "ko"),
        ("*", "ko"),
        ("en-US,en;q=0.9", "ko"),
        ("zh-CN,zh;q=0.9", "zh"),
        ("zh-TW", "zh"),
        ("zh-Hant-HK", "zh"),
        ("ko-KR,ko;q=0.9,zh;q=0.8", "ko"),
        ("en,zh;q=0.5,ko;q=0.4", "zh"),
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
    for lang in ("ko", "zh"):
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
