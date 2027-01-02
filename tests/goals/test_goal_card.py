import re

from app.subjects import members, service


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def make(db, login_as, clock, target="2026-11-12", total=100):
    c = login_as("가온")
    c.n = login_as("나래")
    c.x = login_as("小明")
    sid = service.create_subject(db, clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, clock, sid, uid(db, "나래"), "learner")
    members.add_member(db, clock, sid, uid(db, "小明"), "learner")
    if total:
        db.execute(
            "INSERT INTO subject_goals (subject_id, text, target_date, total, unit, created_by,"
            " created_at) VALUES (?, '교재 끝내기', ?, ?, '쪽', ?, 'n')",
            (sid, target, total, uid(db, "가온")),
        )
    return c, sid


def assign(db, sid, name, status, start, end):
    gid = db.execute("SELECT id FROM subject_goals WHERE subject_id = ?", (sid,)).rows[0]["id"]
    tid = db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, created_at, goal_id, range_start,"
        " range_end) VALUES (?, ?, 't', 'n', ?, ?, ?) RETURNING id",
        (sid, uid(db, "가온"), gid, start, end),
    ).rows[0]["id"]
    db.execute(
        "INSERT INTO task_assignments (task_id, user_id, status) VALUES (?, ?, ?)",
        (tid, uid(db, name), status),
    )


def test_learner_sees_card(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    assign(db, sid, "나래", "approved", 1, 39)
    text = c.n.get(f"/subjects/{sid}").text
    assert "교재 끝내기" in text and "39쪽 · 39%" in text and "D-" in text
    assert "하루" in text and "씩 하면 끝나요" in text
    assert "3명 가운데 0명 달성" not in text and "2명 가운데 0명 달성" in text
    assert "달성했어요" in text and "goal-strong" not in text
    assert "나 39쪽" in text


def test_full_progress_highlights_button(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    assign(db, sid, "나래", "approved", 1, 100)
    text = c.n.get(f"/subjects/{sid}").text
    assert "goal-strong" in text and "100%" in text


def test_teacher_sees_one_line_and_no_bar(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    assign(db, sid, "나래", "approved", 1, 39)
    assign(db, sid, "小明", "approved", 1, 31)
    text = c.get(f"/subjects/{sid}").text
    assert "나래 39% · 小明 31%" in text and "하루 " not in text
    assert 'class="bar"' not in text and "달성했어요</a>" not in text


def test_teacher_line_names_third_learner(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    login_as("하루")
    members.add_member(db, fixed_clock, sid, uid(db, "하루"), "learner")
    assign(db, sid, "나래", "approved", 1, 39)
    assign(db, sid, "小明", "approved", 41, 71)
    assign(db, sid, "하루", "approved", 81, 92)
    assert "나래 39% · 小明 31% · 하루 12%" in c.get(f"/subjects/{sid}").text


def test_no_unit_has_no_double_space(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    db.execute("UPDATE subject_goals SET unit = NULL WHERE subject_id = ?", (sid,))
    text = c.n.get(f"/subjects/{sid}").text
    assert "0 · 0%" in text and "  · " not in text


def test_teacher_line_more_than_three(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    for name in ("다온", "하람"):
        login_as(name)
        members.add_member(db, fixed_clock, sid, uid(db, name), "learner")
    assert "외 1명" in c.get(f"/subjects/{sid}").text


def test_members_tab_has_bars(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    assign(db, sid, "나래", "approved", 1, 39)
    text = c.get(f"/subjects/{sid}?tab=members").text
    assert text.count('class="bar"') == 2 and "39쪽 · 39%" in text
    assert "교재 끝내기" not in text


def test_overdue_shows_only_overdue(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock, target="2020-01-01")
    text = c.n.get(f"/subjects/{sid}").text
    assert "목표 날짜가 지났어요" in text
    assert "씩 하면 끝나요" not in text and "D-" not in text


def test_no_goal(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock, total=None)
    assert "최종 목표 정하기" not in c.get(f"/subjects/{sid}").text
    assert "최종 목표 정하기" not in c.n.get(f"/subjects/{sid}").text
    assert "goal-card" not in c.get(f"/subjects/{sid}").text


def test_list_hides_goal(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    assert "교재 끝내기" not in c.get("/subjects").text


def test_card_css_wraps_and_uses_variables():
    css = open("app/core/static/style.css", encoding="utf-8").read()
    block = css.split("/* 목표 칸과 진행 막대 */")[1]
    assert "flex-wrap: wrap" in block and "overflow-wrap: anywhere" in block
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", block)


def test_members_tab_no_total_has_no_bar(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock, total=0)
    db.execute(
        "INSERT INTO subject_goals (subject_id, text, target_date, total, unit, created_by,"
        " created_at) VALUES (?, '교재 끝내기', NULL, NULL, NULL, ?, 'n')",
        (sid, uid(db, "가온")),
    )
    text = c.get(f"/subjects/{sid}?tab=members").text
    assert 'class="bar"' not in text and "0 · 0%" not in text


def test_card_is_folded_and_full_progress_keeps_button_outside(login_as, db, fixed_clock):
    c, sid = make(db, login_as, fixed_clock)
    assign(db, sid, "나래", "approved", 1, 39)
    text = c.n.get(f"/subjects/{sid}").text
    fold = text[
        text.index('<details class="goal-fold"') : text.index("</details>", text.index("goal-fold"))
    ]
    assert (
        "교재 끝내기" in fold.split("</summary>")[0]
        and 'class="bar"' in fold.split("</summary>")[0]
    )
    assert "나 39쪽" in fold.split("</summary>")[1] and " open" not in fold.split(">")[0]
    assign(db, sid, "나래", "approved", 40, 100)
    text = c.n.get(f"/subjects/{sid}").text
    inside = text[text.index("goal-fold") : text.index("</details>", text.index("goal-fold"))]
    assert "goal-strong" in text and "goal-strong" not in inside
