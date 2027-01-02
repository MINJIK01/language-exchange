from pathlib import Path

from app.tasks.tags import Tag

ROOT = Path(__file__).resolve().parents[2]

SOURCE = """
{% from "_cards.html" import group, row, top_row, fold, add_button, fab with context %}
{% call group("묶음", 2) %}
{{ row("/a", "첫째", tag="글자") }}
{{ row("/b", "둘째", tag=tag) }}
{% endcall %}
{% call group("빈", 0) %}{% endcall %}
{{ fab("/new", "만들기") }}
{{ top_row("/up", "위", "/manage", "관리") }}
{% call fold("더 보기") %}속{% endcall %}
"""


def _html(app):
    env = app.state.templates.env
    return env.from_string(SOURCE).render(
        t=lambda key, **kw: key,
        tag=Tag("tag-green", "check", "tasks.tag.approved"),
    )


def test_fab_is_round_link_with_hidden_icon(app):
    html = _html(app)
    assert 'class="fab" href="/new" aria-label="만들기"' in html
    assert html.split('class="fab"')[1].split("</a>")[0].count('aria-hidden="true"') == 1


def test_row_tag_plain_text_is_gray_and_tag_object_uses_tag_partial(app):
    html = _html(app)
    assert '<span class="tag tag-gray">글자</span>' in html
    assert "tag tag-green" in html and "tasks.tag.approved" in html


def test_top_row_uses_back_partial_and_bold_manage_link(app):
    html = _html(app)
    assert "back-label" in html and "data-nav-up" in html
    assert 'class="manage-link" href="/manage"' in html


def test_fold_has_arrow(app):
    html = _html(app)
    assert '<details class="fold">' in html
    assert "<summary><span>더 보기</span><svg" in html


def test_base_has_body_class_block(app):
    from jinja2 import ChoiceLoader, DictLoader

    env = app.state.templates.env
    env.loader = ChoiceLoader(
        [
            DictLoader(
                {"x.html": '{% extends "base.html" %}{% block body_class %}card-page{% endblock %}'}
            ),
            env.loader,
        ]
    )
    out = env.get_template("x.html").render(t=lambda k, **kw: k, lang="ko", nav=None)
    assert '<body class="card-page"' in out
    plain = env.get_template("base.html").render(t=lambda k, **kw: k, lang="ko", nav="me")
    assert "has-nav" in plain and "card-page" not in plain


def _render(app, source):
    env = app.state.templates.env
    labels = {"nav.more": "더보기"}
    return env.from_string(source).render(t=lambda key, **kw: labels.get(key, key))


def test_more_menu_is_empty_without_items(app):
    src = '{% from "_cards.html" import more_menu with context %}{{ more_menu([]) }}'
    assert _render(app, src).strip() == ""


def test_more_menu_is_details_with_label_and_danger_item(app):
    src = (
        '{% from "_cards.html" import more_menu with context %}'
        '{{ more_menu([("/a", "고치기"), ("/b", "멈추기", "danger")]) }}'
    )
    html = _render(app, src)
    assert '<details class="more">' in html
    assert 'aria-label="더보기"' in html
    assert '<a href="/a">고치기</a>' in html
    assert '<a href="/b" class="danger">멈추기</a>' in html


def test_fold_line_open_attribute(app):
    head = '{% from "_cards.html" import fold_line with context %}'
    closed = _render(app, head + '{% call fold_line("댓글") %}속{% endcall %}')
    opened = _render(
        app, head + '{% call fold_line("댓글", open=true, id="comments") %}속{% endcall %}'
    )
    assert '<details class="fold-line">' in closed
    assert '<details class="fold-line" id="comments" open>' in opened


def test_more_label_in_three_languages():
    import tomllib

    for lang, word in (("ko", "더보기"), ("zh", "更多"), ("en", "More")):
        path = ROOT / f"app/core/i18n/{lang}.toml"
        assert tomllib.loads(path.read_text())["nav"]["more"] == word


def _peek(app, n, missed=0):
    src = (
        '{% from "_cards.html" import peek with context %}'
        '{% call(i) peek(items, missed) %}<a class="row">줄{{ i }}</a>{% endcall %}'
    )
    return app.state.templates.env.from_string(src).render(
        t=lambda key, **kw: key + str(kw.get("count", "")),
        items=list(range(1, n + 1)),
        missed=missed,
    )


def test_peek_shows_everything_up_to_five_rows(app):
    for n in (4, 5):
        html = _peek(app, n)
        assert "<details" not in html
        assert html.count('class="row"') == n


def test_peek_folds_from_six_rows_and_reads_fifth_once(app):
    html = _peek(app, 6)
    assert "<details" in html
    assert html.count('aria-hidden="true"') == 1
    hidden = html.split('aria-hidden="true"')[1].split("</div>")[0]
    assert "줄5" in hidden
    assert html.count("줄5") == 2
    assert html.split("</summary>")[1].count("줄5") == 1
    assert html.split("<details")[0].count("줄") == 4


def test_peek_labels_count_and_missed(app):
    html = _peek(app, 8, missed=2)
    assert 'aria-label="peek.expand4"' in html
    assert 'aria-label="peek.collapse"' in html
    assert "peek.missed2" in html
    assert "peek.missed" not in _peek(app, 8)
    assert "더 보기" not in html


def test_peek_collapsed_is_a_fold_line(app):
    src = (
        '{% from "_cards.html" import peek with context %}'
        '{% call(i) peek([1, 2], collapsed="나중에 2") %}<a class="row">{{ i }}</a>{% endcall %}'
    )
    html = app.state.templates.env.from_string(src).render(t=lambda k, **kw: k)
    assert "fold-line" in html and "나중에 2" in html


def test_review_row_name_tag_is_blue(app):
    env = app.state.templates.env
    source = '{% from "_cards.html" import task_row with context %}{{ task_row(r, review=true) }}'
    r = {
        "href": "/t",
        "title": "받아쓰기",
        "subject": "일본어",
        "people": 1,
        "first_name": "가온",
        "repeat": None,
        "comments": 0,
        "nudger": "",
        "tag": None,
    }
    html = env.from_string(source).render(t=lambda key, **kw: key, r=r)
    assert '<span class="tag tag-blue">가온</span>' in html
