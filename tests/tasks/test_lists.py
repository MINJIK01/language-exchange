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
    assert "오늘 할 일</h2>" in text
    for shown in ("오늘꺼", "엿새전", "다시꺼"):
        assert shown in text
    assert "여드레전" not in text and "내일꺼" not in text
    assert "확인해 줄 일" not in text and 'href="/tasks"' in text


def test_review_section_excludes_own(world, db):
    owner, learner, sid = world
    add_task(db, sid, "나래글", "2026-11-05", "submitted")
    assert "확인해 줄 일</h2>" in owner.get("/").text
    assert "나래글" in owner.get("/").text
    page = learner.get("/").text
    assert "확인해 줄 일" not in page and "나래글" not in page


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
    add_task(db, sid, "할것", "2026-11-05")
    add_task(db, sid, "냈음", "2026-11-05", "submitted")
    add_task(db, sid, "끝남", "2026-11-05", "approved")
    text = learner.get("/tasks").text
    for s in ("해야 할 일", "제출한 일", "끝낸 일", "할것", "냈음", "끝남"):
        assert s in text
    zh = login_as("바다", lang="zh")
    members.add_member(db, fixed_clock, sid, uid(db, "바다"), "learner")
    uids = uid(db, "바다")
    for title, status in (("a", "todo"), ("b", "submitted"), ("c", "approved")):
        t = add_task(db, sid, title, "2026-11-05", status)
        db.execute(
            "UPDATE task_assignments SET user_id = ? WHERE task_id = ? AND user_id = ?",
            (uids, t, uid(db, "나래")),
        )
    text = zh.get("/tasks").text
    for s in ("待完成", "已提交", "已完成"):
        assert s in text


def test_approved_paging(world, db):
    _, learner, sid = world
    for i in range(51):
        add_task(db, sid, f"끝{i:02d}", "2026-10-01", "approved")
    assert learner.get("/tasks").text.count('class="subject-link"') == 50
    assert learner.get("/tasks?page=2").text.count('class="subject-link"') == 1
    assert learner.get("/tasks?page=zzz").status_code == 200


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
    review = text.split("확인해 줄 일</h2>")[1]
    assert review.count(f'/tasks/{t}?next=/"') == 2
    assert "나래 · 수학" in review and "다솜 · 수학" in review
    today = text.split("확인해 줄 일</h2>")[0]
    assert "next=" not in today
    assert "next=" not in learner.get("/tasks").text
    assert "나래 · 수학" not in learner.get("/tasks").text


def test_review_long_names_use_no_fixed_width(world, db):
    owner, _, sid = world
    add_task(db, sid, "가" * 80, "2026-11-03", "submitted")
    assert "width:" not in owner.get("/").text.replace("max-width", "")
