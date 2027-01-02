# ruff: noqa: E501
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


def test_long_english_text_wraps_at_360px():
    nav = rule(".bottom-nav a")
    for decl in ("min-width: 0", "overflow-wrap: anywhere", "flex: 1 1 0"):
        assert decl in nav
    assert "flex-wrap: wrap" in rule(".list-row")
    assert "flex-wrap: wrap" in rule(".actions")
    assert "max-width: 100%" in rule(".btn")
    assert "overflow-wrap: anywhere" in rule(".btn")
    tag = rule(".tag-wrap")
    assert "max-width: 100%" in tag
    tag_rules = re.findall(r"(?m)^\.tag\s*\{([^}]*)\}", CSS)
    assert any("max-width: 100%" in r and "min-width: 0" in r for r in tag_rules)
    assert "overflow-wrap: anywhere" in rule("body")


def test_css_colors_only_in_root_variables():
    outside = CSS.split("}", 1)[1]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", outside)


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_common_card_variables_and_soft_contrast():
    root = rule(":root")
    for decl in ("--page: #f1f4f2", "--soft: #5b6460", "--line: #e6eae8"):
        assert decl in root
    assert _contrast("#5b6460", "#ffffff") >= 4.5
    assert _contrast("#5b6460", "#f1f4f2") >= 4.5


def test_card_rules():
    card = rule(".card")
    assert "border-radius: 14px" in card and "padding: 14px" in card
    assert "margin: 0 0 12px" in card
    assert "min-height: 54px" in rule(".row")
    assert "font-size: 16px" in rule(".row-title")
    assert "font-size: 13px" in rule(".row-sub")
    assert "white-space: nowrap" in rule(".row .tag")
    assert "appearance: none" in rule("select,\nselect.input")
    assert "min-height: 44px" in rule("select,\nselect.input")


def test_select_input_keeps_arrow_and_right_padding():
    body = rule("select,\nselect.input")
    assert "appearance: none" in body
    assert "background-image" in body
    assert "background:" not in body
    assert "padding: 0.5rem 2.25rem 0.5rem 0.75rem" in body
    assert "background-color" in body  # select.input (0,1,1) out-ranks .input (0,1,0)
    assert "background:" in rule(".input")  # select.input must out-rank this


def test_card_page_and_fold_rules():
    assert "font-size: 23px" in rule("body.card-page h1")
    assert "font-weight: 600" in rule(".row-title")
    assert "1px solid var(--line)" in rule(".row + .row")
    assert "rotate(180deg)" in rule("details.fold[open] > summary svg")
    assert "min-height: 30px" in rule(".pill")
    assert "inset: -7px 0" in rule(".pill::after")
    assert "font-weight: 700" in rule(".top-row .manage-link")


def test_row_group_title_select_polish():
    assert "padding: 6px 0" in rule(".row")
    assert "align-items: flex-end" in rule(".group-title")
    assert "border: 1px solid var(--border)" in rule("select,\nselect.input")


def test_css_braces_balanced():
    text = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    text = re.sub(r"url\([^)]*\)", "", text)
    depth = 0
    for ch in text:
        depth += ch == "{"
        depth -= ch == "}"
        assert depth >= 0
    assert depth == 0


def test_tabs_current_is_green():
    body = rule('.tabs a[aria-current="page"]')
    assert "color: var(--green)" in body
    assert "border-bottom-color: var(--green)" in body


def test_tags_do_not_wrap_and_body_does_not_scroll_sideways():
    tag_rules = re.findall(r"(?m)^\.tag\s*\{([^}]*)\}", CSS)
    assert any("white-space: nowrap" in r and "flex-shrink: 0" in r for r in tag_rules)
    assert "overflow-x: hidden" in rule("body")
    assert "overflow-wrap: anywhere" in rule("body")
    assert "max-width: 640px" in rule("main")


def test_remaining_screens_use_card_structure():
    names = [
        "app/auth/templates/auth/login.html",
        "app/auth/templates/auth/join.html",
        "app/subjects/templates/invite/page.html",
        "app/subjects/templates/subjects/new.html",
        "app/subjects/templates/subjects/manage.html",
        "app/subjects/templates/subjects/manage_confirm.html",
        "app/goals/templates/goals/form.html",
        "app/tasks/templates/tasks/new.html",
        "app/tasks/templates/tasks/edit.html",
        "app/tasks/templates/tasks/delete.html",
        "app/core/templates/error.html",
    ]
    for name in names:
        text = (ROOT / name).read_text()
        assert "{% call card() %}" in text, name
        assert "card-page" in text, name
        assert '{% include "_back.html" %}' not in text, name


def test_cards_that_start_or_end_with_a_button_or_fold_keep_14px_inside():
    assert "padding: 14px" in rule(".card")
    assert "margin-top: 0" in rule(
        ".card > .actions:first-child,\n.card > form:first-child > .actions:first-child"
    )
    assert "margin-top: 0" in rule(".card > .comment-form:first-child > .comment-write:first-child")
    body = rule(
        ".card:has(> details.fold.field:last-child:not([open])),\n"
        ".card:has(> form:last-child > details.fold.field:last-child:not([open])),\n"
        ".card:has(> .card-foot:last-child)"
    )
    assert "padding-bottom: 3px" in body


def test_input_focus_ring_stays_clear_of_hint():
    body = rule(".input:focus-visible")
    for decl in (
        "outline: 2px solid var(--green)",
        "outline-offset: 0",
        "border-color: var(--green)",
    ):
        assert decl in body
    width = int(re.search(r"outline: (\d+)px", body).group(1))
    offset = int(re.search(r"outline-offset: (\d+)", body).group(1))
    hint = rule(".field > .hint,\n.card form .field > .hint")
    gap = int(re.search(r"margin-top: (\d+)px", hint).group(1))
    assert gap == 3
    assert "padding-left: 4px" in hint
    assert width + offset < gap
    base = rule(".hint")
    assert "font-size: 13px" in base
    assert "line-height: 1.2" in base
    desc = rule('textarea[name="description"]')
    for decl in ("field-sizing: content", "min-height: 66px", "max-height: 240px"):
        assert decl in desc
    assert "outline-offset: 0" in rule(".day input:focus-visible + span")


def test_redo_card_keeps_full_top_padding_and_yellow_box_is_even():
    assert "> .card-head:first-child" in CSS
    body = rule(".review.review-redo")
    assert "margin-top: 8px" in body and "margin-bottom: 8px" in body


def test_redo_box_gaps_and_inner_paragraph_margin_are_even():
    box = rule(".review.review-redo")
    top = int(re.search(r"margin-top: (\d+)px", box).group(1))
    bottom = int(re.search(r"margin-bottom: (\d+)px", box).group(1))
    after = int(
        re.search(r"margin-top: (\d+)px", rule(".review.review-redo + .task-body")).group(1)
    )
    assert top == bottom == after == 8
    assert "margin-bottom: 0" in rule(".review.review-redo > p:last-child")
