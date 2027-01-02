from app.subjects import service
from tests.subjects.test_board_limits import add, setup


def test_board_now_group_folds_eight_rows_with_missed(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    for i in range(8):
        add(db, sid, me, f"놓침{i}", "2026-11-01", "todo")
    html = c.get(f"/subjects/{sid}").text
    assert 'class="group-title">지금 할 것<span class="count">8</span>' in html
    assert html.count('class="peek-more"') == 1
    assert "놓친 것 4개" in html


def test_board_no_missed_label_when_nothing_missed_is_folded(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    for i in range(7):
        add(db, sid, me, f"오늘{i}", "2026-11-03", "todo")
    html = c.get(f"/subjects/{sid}").text
    assert 'class="peek-more"' in html and "peek-missed" not in html


def test_later_is_one_fold_line(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    for i in range(5):
        add(db, sid, me, f"멀리{i}", "2026-11-09", "todo")
    html = c.get(f"/subjects/{sid}").text
    assert "<span>나중에 5</span>" in html and "fold-line" in html
    assert 'class="count">5' not in html
    assert html.index("fold-line") < html.index("멀리0")


def test_today_folds_eight_and_all_tasks_does_not(login_as, db, fixed_clock):
    c, sid, me = setup(login_as, db, fixed_clock)
    for i in range(8):
        add(db, sid, me, f"오늘{i}", "2026-11-03", "todo")
    html = c.get("/").text
    assert 'class="group-title">지금 할 것<span class="count">8</span>' in html
    assert 'class="peek-more"' in html
    assert "peek" not in c.get("/tasks").text.replace("peek.js", "")


def test_peek_renders_in_three_languages(login_as, db, fixed_clock):
    for lang in ("ko", "zh", "en"):
        name = f"하늘{lang}"
        c = login_as(name, lang=lang)
        uid = db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]
        sid = service.create_subject(db, fixed_clock, uid, "수학", "learn", "learner")["id"]
        for i in range(8):
            add(db, sid, uid, f"오늘{i}", "2026-11-03", "todo")
        html = c.get("/").text
        assert 'class="peek-more"' in html
        assert "peek." not in html


def test_card_list_and_participants_have_no_peek(login_as, db, fixed_clock):
    from app.cards import service as cards

    c, sid, me = setup(login_as, db, fixed_clock)
    service.set_cards(db, sid, True, None)
    for i in range(8):
        cards.add_card(db, fixed_clock, sid, me, f"단어{i}", back=f"뜻{i}")
    for url in (f"/subjects/{sid}?tab=cards", f"/subjects/{sid}/manage"):
        html = c.get(url).text
        assert "peek-more" not in html, url


def test_more_menu_is_capped_to_the_screen_and_peek_key_has_tab():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "app/core/static"
    css = (root / "style.css").read_text()
    menu = css.split(".menu {")[1].split("}")[0]
    assert "max-width: calc(100vw - 24px)" in menu and "right: 0" in menu
    assert "location.pathname + location.search" in (root / "nav.js").read_text()
