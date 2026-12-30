from app.tasks.tags import Tag

SOURCE = """
{% from "_cards.html" import group, row, top_row, fold, add_button with context %}
{% call group("묶음", 2, add_href="/new", add_label="만들기") %}
{{ row("/a", "첫째", tag="글자") }}
{{ row("/b", "둘째", tag=tag) }}
{% endcall %}
{% call group("빈", 0) %}{% endcall %}
{{ top_row("/up", "위", "/manage", "관리") }}
{% call fold("더 보기") %}속{% endcall %}
"""


def _html(app):
    env = app.state.templates.env
    return env.from_string(SOURCE).render(
        t=lambda key, **kw: key,
        tag=Tag("tag-green", "check", "tasks.tag.approved"),
    )


def test_group_title_has_optional_add_pill(app):
    html = _html(app)
    assert html.count('class="group-action"') == 1
    assert 'class="pill" href="/new"' in html
    assert "<svg" in html.split("group-action")[1]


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
