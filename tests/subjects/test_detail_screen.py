from datetime import date

from app.subjects import members, service
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def setup(login_as, db, clock, kind="learn", role="helper"):
    c = login_as("가온")
    c.other = login_as("나래")
    sid = service.create_subject(db, clock, uid(db, "가온"), "수학", kind, role)["id"]
    return c, sid


def add_done(db, sid, me, count):
    for i in range(count):
        db.execute(
            "INSERT INTO tasks (subject_id, created_by, title, due_date, created_at)"
            " VALUES (?, ?, ?, '2026-01-01', 'x')",
            (sid, me, f"끝{i:03d}"),
        )


def test_members_tab_and_unknown_tab(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 8))
    r = c.get(f"/subjects/{sid}?tab=members")
    assert "나래" in r.text and '<span class="row-title">나<' in r.text and "숙제" not in r.text
    assert r.text.count('aria-current="page"') == 2  # bottom nav + tab
    assert f'href="/subjects/{sid}?tab=members" data-nav-up aria-current="page"' in r.text
    r = c.get(f"/subjects/{sid}?tab=zzz")
    assert "숙제" in r.text
    assert f'href="/subjects/{sid}" data-nav-up aria-current="page"' in r.text


def test_tab_counts_skip_done_and_empty_groups_hidden(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    add_done(db, sid, uid(db, "가온"), 3)
    text = c.get(f"/subjects/{sid}").text
    assert "할 일 0" not in text and "참여자 1" in text
    assert ">할 일</a>" in text
    for title in ("지금 할 일", "확인할 일", "이번 주", "나중에"):
        assert title not in text
    assert "아직 할 일이 없어요" in text and f"/subjects/{sid}/tasks/new" in text
    assert "끝낸 일 3" in text


def test_manage_and_leave_links_by_role(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    text = c.get(f"/subjects/{sid}?tab=members").text
    assert f"/subjects/{sid}/manage" in text and "/leave" not in text
    n = c.other
    text = n.get(f"/subjects/{sid}?tab=members").text
    assert f"/subjects/{sid}/manage" not in text and f"/subjects/{sid}/leave" in text
    assert "/leave" not in n.get(f"/subjects/{sid}").text


def test_done_paging(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    add_done(db, sid, uid(db, "가온"), 51)
    assert c.get(f"/subjects/{sid}").text.count('class="row"') == 10
    text = c.get(f"/subjects/{sid}?more=1").text
    assert text.count('class="row"') == 50
    assert f"/subjects/{sid}?more=1&page=2" in text
    second = c.get(f"/subjects/{sid}?page=2").text
    assert second.count('class="row"') == 1 and f"/subjects/{sid}?more=1&page=1" in second
    last = c.get(f"/subjects/{sid}?page=999").text
    assert last.count('class="row"') == 1 and "page=998" not in last


def test_stranger_is_404_and_archived_has_no_create(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    assert login_as("다솜").get(f"/subjects/{sid}").status_code == 404
    create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 8))
    service.archive_subject(db, fixed_clock, sid)
    text = c.get(f"/subjects/{sid}").text
    assert "숙제" in text and f"/subjects/{sid}/tasks/new" not in text


def test_head_is_one_block_with_manage_link(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    text = c.get(f"/subjects/{sid}").text
    head = text[text.index('<header class="subject-head">') : text.index("</header>")]
    assert 'class="manage-link"' in head and ">관리</a>" in head and "<nav" in head


def test_members_tab_leave_link_only_for_non_creator(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock)
    assert "leave-link" not in c.get(f"/subjects/{sid}?tab=members").text
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    text = c.other.get(f"/subjects/{sid}?tab=members").text
    assert f'class="leave-link" href="/subjects/{sid}/leave">과목 나가기</a>' in text
    assert '<small class="member-role">선생</small>' in text


def test_together_head_shows_kind_without_role(login_as, db, fixed_clock):
    c, sid = setup(login_as, db, fixed_clock, kind="together", role="learner")
    text = c.get(f"/subjects/{sid}").text
    assert '<p class="head-sub">함께 하기' in text and "·" not in text.split("</header>")[0]
