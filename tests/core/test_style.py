import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / "app/core/static/style.css").read_text()


def rule(selector: str) -> str:
    match = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert match, selector
    return match.group(1)


def test_actions_rule():
    body = rule(".actions")
    for decl in ("display: flex", "flex-wrap: wrap", "gap: 10px 8px", "margin: 12px 0"):
        assert decl in body
    assert "column-gap: 16px" in rule(".actions-wide")
    assert ".invite-actions" not in CSS


def test_btn_is_compact_with_wider_hit_area():
    body = rule(".btn")
    for decl in (
        "min-height: 38px",
        "padding: 0.3rem 1rem",
        "font-size: 0.9375rem",
        "position: relative",
    ):
        assert decl in body
    after = rule(".btn::after")
    assert 'content: ""' in after
    assert "position: absolute" in after
    assert "inset: -4px 0" in after
    assert "min-height: 42px" in rule(".btn-block")


def test_vertical_spacing_rules():
    assert "line-height: 1.5" in rule("body")
    assert "margin: 0.25rem 0 0.75rem" in rule("h1")
    assert "line-height: 1.3" in rule("h1")
    assert "margin: 1.25rem 0 0.25rem" in rule("h2")
    assert "line-height: 1.35" in rule("h2")
    assert "margin: 0 0 0.5rem" in rule("p")
    assert "line-height: 1.6" in rule(".pre-line")
    assert "line-height: 1.6" in rule(".submission")


def test_tap_targets_keep_44px():
    assert "min-height: 44px" in rule(".input")
    assert "min-height: 44px" in rule(".list-row")
    assert "min-height: 44px" in rule(".subject-link")
    assert "height: var(--nav-height)" in rule(".bottom-nav")


def test_add_form_stays_on_one_line():
    assert "flex-wrap: nowrap" in rule(".add-form")
    assert "min-width: 0" in rule(".add-form > span")


def test_templates_group_buttons_with_actions():
    templates = list((ROOT / "app").rglob("templates/**/*.html"))
    assert templates
    for path in templates:
        text = path.read_text()
        assert not re.search(r'<p>\s*<a class="btn[^>]*>[^<]*</a>\s*</p>', text), path
    detail = (ROOT / "app/subjects/templates/subjects/detail.html").read_text()
    manage = (ROOT / "app/subjects/templates/subjects/manage.html").read_text()
    confirm = (ROOT / "app/subjects/templates/subjects/manage_confirm.html").read_text()
    assert 'class="actions"' in detail
    assert 'class="actions"' in manage
    assert "actions actions-wide" in confirm


def test_lang_switch_is_one_equal_row():
    assert "display: flex" in rule(".lang-switch")
    assert "flex-wrap" not in rule(".lang-switch")
    body = rule(".lang-btn")
    assert "min-height: 44px" in body
    assert "flex: 1 1 0" in body
    assert "min-width: 0" in body
    assert "font-weight: 700" in rule('.lang-btn[aria-pressed="true"]')
