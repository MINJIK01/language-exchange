import re

import pytest

from app.core.i18n import MESSAGES_DIR, Translator, load_messages, pick_language
from app.core.templating import TEMPLATE_DIRS


def test_message_files_have_the_same_keys():
    m = load_messages(MESSAGES_DIR)
    assert set(m) == {"ko", "zh"}
    assert set(m["ko"]) == set(m["zh"])


def test_every_key_used_in_templates_exists():
    m = load_messages(MESSAGES_DIR)
    pattern = re.compile(r"""\bt\(\s*["']([a-z0-9_.]+)["']""")
    used = {
        k
        for d in TEMPLATE_DIRS
        for f in d.rglob("*.html")
        for k in pattern.findall(f.read_text("utf-8"))
    }
    assert used  # base.html, error.html이 키를 쓴다
    assert used <= set(m["ko"])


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
    assert t.t("zh", "hi", name="민지") == "你好 민지"
    with pytest.raises(KeyError):
        t.t("ko", "nope")
