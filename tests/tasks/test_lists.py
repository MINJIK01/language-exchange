from pathlib import Path

import pytest

from app.subjects import members, service

ROOT = Path(__file__).resolve().parents[2]


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    owner = login_as("가온")
    learner = login_as("나래")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    return owner, learner, sid


def add_task(db, sid, title, due, status="todo", user="나래"):
    """Insert a task and an assignment directly so past due dates are possible."""
    t = db.execute(
        "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
        " VALUES (?, ?, ?, ?, '2026-10-01') RETURNING id",
        (sid, uid(db, "가온"), title, due),
    ).rows[0]["id"]
    db.execute(
        "INSERT INTO task_assignments (task_id, user_id, status) VALUES (?, ?, ?)",
        (t, uid(db, user), status),
    )
    return t


def test_today_section_windows(world, db):
    _, learner, sid = world  # fixed clock: 2026-11-03 in Seoul
    add_task(db, sid, "오늘꺼", "2026-11-03")
    add_task(db, sid, "엿새전", "2026-10-28")
    add_task(db, sid, "여드레전", "2026-10-26")
    add_task(db, sid, "다시꺼", "2026-10-01", "redo")
    add_task(db, sid, "내일꺼", "2026-11-04")
    text = learner.get("/").text
    assert "지금 할 것<span" in text
    for shown in ("오늘꺼", "엿새전", "다시꺼"):
        assert shown in text
    assert "여드레전" not in text and "내일꺼" not in text
    assert "확인해 줄 것" not in text and 'href="/tasks"' in text


def test_review_section_excludes_own(world, db):
    owner, learner, sid = world
    add_task(db, sid, "나래글", "2026-11-05", "submitted")
    assert "확인해 줄 것<span" in owner.get("/").text
    assert "나래글" in owner.get("/").text
    page = learner.get("/").text
    assert "확인해 줄 것" not in page and "나래글" not in page


def test_empty_home_hides_sections(world):
    owner, _, _ = world
    text = owner.get("/").text
    assert "오늘 할 일이 없어요" in text
    assert "</h2>" not in text


def test_new_hint_text(login_as):
    text = login_as("다솜").get("/").text
    assert "과목을 만들고 할 일을 정해 보세요." in text
    assert "내 보세요" not in (ROOT / "app/core/i18n/ko.toml").read_text()
    zh = login_as("바다", lang="zh").get("/").text
    assert "创建一个科目，然后安排任务吧。" in zh


def test_tasks_sections_ko_and_zh(world, db, login_as, fixed_clock):
    _, learner, sid = world
    add_task(db, sid, "할것", "2026-11-03")
    add_task(db, sid, "냈음", "2026-11-05", "submitted")
    add_task(db, sid, "끝남", "2026-11-05", "approved")
    text = learner.get("/tasks").text
    for s in ("지금 할 것", "확인 기다리는 것", "끝낸 일", "할것", "냈음", "끝남"):
        assert s in text
    zh = login_as("바다", lang="zh")
    members.add_member(db, fixed_clock, sid, uid(db, "바다"), "learner")
    add_task(db, sid, "a", "2026-11-03", user="바다")
    add_task(db, sid, "b", "2026-11-05", "submitted", user="바다")
    add_task(db, sid, "c", "2026-11-05", "approved", user="바다")
    text = zh.get("/tasks").text
    for s in ("现在要做", "等待确认", "已完成"):
        assert s in text


def test_all_tasks_group_order_and_folded_done(world, db):
    _, learner, sid = world  # today is Tue 2026-11-03
    add_task(db, sid, "끝1", "2026-11-01", "approved")
    add_task(db, sid, "기다림1", "2026-11-04", "submitted")
    add_task(db, sid, "나중1", "2026-11-20")
    add_task(db, sid, "이번주1", "2026-11-06")
    add_task(db, sid, "지금1", "2026-11-03")
    text = learner.get("/tasks").text
    order = [text.index(k) for k in ("지금1", "이번주1", "나중1", "기다림1")]
    assert order == sorted(order)
    titles = ["지금 할 것<", "이번 주<", "나중에<", "확인 기다리는 것<"]
    pos = [text.index(k) for k in titles]
    assert pos == sorted(pos)
    done = text.index('<details class="fold">')
    assert text.index("기다림1") < done < text.index("끝1")
    assert "끝낸 일" in text[done : text.index("끝1")]
    assert " open" not in text[done : done + 30]


def test_all_tasks_done_count_and_second_page(world, db):
    _, learner, sid = world
    for i in range(51):
        add_task(db, sid, f"끝{i:02d}", "2026-10-01", "approved")
    first = learner.get("/tasks").text
    assert first.count('class="row"') == 50
    assert "끝낸 일 51개" in first and '<details class="fold">' in first
    assert "/tasks?page=2" in first
    second = learner.get("/tasks?page=2").text
    assert second.count('class="row"') == 1
    assert '<details class="fold" open>' in second and "/tasks?page=1" in second


def test_all_tasks_shows_review_and_missed_groups_to_teacher(world, db):
    owner, _, sid = world
    add_task(db, sid, "냈음", "2026-11-05", "submitted")
    add_task(db, sid, "놓침", "2026-10-30", "todo")
    text = owner.get("/tasks").text
    titles = ["확인해 줄 것<", "놓친 사람이 있는 것<"]
    pos = [text.index(k) for k in titles]
    assert pos == sorted(pos)
    assert "나래 · 수학" in text
    assert "1명 기다림" in text and "1명 놓침" in text


def test_card_page_on_the_four_screens(world, db):
    owner, _, sid = world
    add_task(db, sid, "할것", "2026-11-03")
    for path in ("/", "/tasks", "/subjects", f"/subjects/{sid}"):
        assert "card-page" in owner.get(path).text.split("<body", 1)[1].split(">", 1)[0]


def test_left_subject_hidden_and_rejoin_resumes(world, db, fixed_clock):
    _, learner, sid = world
    add_task(db, sid, "숨김글", "2026-11-05")
    add_task(db, sid, "끝난글", "2026-11-05", "approved")
    members.leave_subject(db, fixed_clock, sid, uid(db, "나래"))
    for page in ("/", "/tasks"):
        text = learner.get(page).text
        assert "숨김글" not in text and "끝난글" not in text and "수학" not in text
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    text = learner.get("/tasks").text
    assert "숨김글" in text and "끝난글" in text


def test_non_participating_subject_hidden(world, login_as, db):
    _, _, sid = world
    stranger = login_as("마루")
    add_task(db, sid, "남의글", "2026-11-03", "submitted")
    for page in ("/", "/tasks"):
        text = stranger.get(page).text
        assert "남의글" not in text and "수학" not in text


def test_left_person_unconfirmed_hidden_from_review(world, db, fixed_clock):
    owner, _, sid = world
    add_task(db, sid, "나간글", "2026-11-05", "submitted")
    members.leave_subject(db, fixed_clock, sid, uid(db, "나래"))
    assert "나간글" not in owner.get("/").text


def test_archived_subject_hidden(world, db):
    owner, learner, sid = world
    add_task(db, sid, "보관글", "2026-11-03")
    add_task(db, sid, "확인글", "2026-11-03", "submitted")
    db.execute("UPDATE subjects SET archived_at = '2026-11-01' WHERE id = ?", (sid,))
    for client in (owner, learner):
        for page in ("/", "/tasks"):
            text = client.get(page).text
            assert "보관글" not in text and "확인글" not in text and "수학" not in text


def test_timezones_decide_today(login_as, db, fixed_clock):
    # 2026-11-02 15:00 UTC: Seoul is already Nov 3, New York is still Nov 2
    login_as("가온")
    seoul = login_as("다솜")
    ny = login_as("나래", timezone="America/New_York")
    owner = uid(db, "가온")
    sid_a = service.create_subject(db, fixed_clock, owner, "수학", "learn", "helper")["id"]
    sid_b = service.create_subject(db, fixed_clock, owner, "영어", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid_a, uid(db, "다솜"), "learner")
    members.add_member(db, fixed_clock, sid_b, uid(db, "나래"), "learner")
    add_task(db, sid_a, "서울오늘", "2026-11-03", user="다솜")
    add_task(db, sid_a, "서울어제", "2026-11-02", user="다솜")
    add_task(db, sid_b, "뉴욕내일", "2026-11-03", user="나래")
    add_task(db, sid_b, "뉴욕오늘", "2026-11-02", user="나래")
    text = seoul.get("/").text
    assert "서울오늘" in text and "서울어제" in text and "뉴욕" not in text
    text = ny.get("/").text
    assert "뉴욕오늘" in text and "뉴욕내일" not in text


def test_review_links_next_and_submitter_names(world, db, login_as, fixed_clock):
    owner, learner, sid = world
    login_as("다솜")
    members.add_member(db, fixed_clock, sid, uid(db, "다솜"), "learner")
    add_task(db, sid, "같은글", "2026-11-03", "submitted")
    t = db.execute("SELECT id FROM tasks WHERE title = '같은글'").rows[0]["id"]
    db.execute(
        "INSERT INTO task_assignments (task_id, user_id, status) VALUES (?, ?, 'submitted')",
        (t, uid(db, "다솜")),
    )
    add_task(db, sid, "할것", "2026-11-03")
    text = owner.get("/").text
    review = text.split("확인해 줄 것<")[1]
    assert review.count(f'/tasks/{t}?next=/"') == 1
    assert "나래, 다솜" not in review and "2명" in review and "수학" in review
    today = text.split("확인해 줄 것<")[0]
    assert "next=" not in today
    assert "next=" not in learner.get("/tasks").text
    assert "나래, 다솜" not in learner.get("/tasks").text


def test_review_long_names_use_no_fixed_width(world, db):
    owner, _, sid = world
    add_task(db, sid, "가" * 80, "2026-11-03", "submitted")
    assert "width:" not in owner.get("/").text.replace("max-width", "")


def comment(db, task_id, user="나래"):
    db.execute(
        "INSERT INTO task_comments (task_id, user_id, body, created_at) VALUES (?, ?, '글', ?)",
        (task_id, uid(db, user), "2026-11-01T00:00:00+00:00"),
    )


def test_comment_count_on_rows_only_when_there_are_comments(world, db):
    owner, learner, sid = world
    with_comments = add_task(db, sid, "댓글있음", "2026-11-03")
    add_task(db, sid, "댓글없음", "2026-11-03")
    comment(db, with_comments)
    comment(db, with_comments, "가온")
    page = learner.get("/tasks").text
    assert page.count("댓글 2") == 1 and "댓글 0" not in page
    assert "댓글 2" not in learner.get(f"/subjects/{sid}").text
    assert owner.get(f"/subjects/{sid}").text.count("댓글 2") == 1
    assert "댓글 2" not in learner.get("/").text


def test_comment_query_count_does_not_grow_with_rows(world, db, monkeypatch):
    _, learner, sid = world
    me = uid(db, "나래")
    calls = []
    real = db.execute
    monkeypatch.setattr(db, "execute", lambda *a, **k: (calls.append(a[0]), real(*a, **k))[1])
    from datetime import date

    from app.tasks.queries import load_items

    first = add_task(db, sid, "하나", "2026-11-03")
    comment(db, first)
    calls.clear()
    load_items(db, me, date(2026, 11, 3))
    one = len(calls)
    for n in range(5):
        comment(db, add_task(db, sid, f"더{n}", "2026-11-03"))
    calls.clear()
    items = load_items(db, me, date(2026, 11, 3))
    assert len(items) == 6 and sum(i.comments for i in items) == 6
    assert len(calls) == one == 1


def test_today_rows_show_no_comment_count_or_repeat(world, db):
    owner, learner, sid = world
    mine = add_task(db, sid, "풀이", "2026-11-03", "todo")
    waiting = add_task(db, sid, "정리", "2026-11-03", "submitted")
    comment(db, mine)
    comment(db, waiting)
    for text in (learner.get("/").text, owner.get("/").text):
        assert "댓글 1" not in text
