import re

from app.core.clock import local_today
from app.subjects import members, service
from app.subjects.overview import list_user_subjects, subject_counts
from app.tasks.service import ensure_assignments
from tests.tasks.test_lists import add_task, uid


class Counting:
    def __init__(self, db):
        self.db = db
        self.calls = 0

    def execute(self, *args, **kwargs):
        self.calls += 1
        return self.db.execute(*args, **kwargs)

    def batch(self, *args, **kwargs):
        self.calls += 1
        return self.db.batch(*args, **kwargs)


def _subject(db, clock, name, kind="learn"):
    sid = service.create_subject(db, clock, uid(db, "가온"), name, kind, "helper")["id"]
    members.add_member(db, clock, sid, uid(db, "나래"), "learner")
    return sid


def test_tags_now_then_review_then_none(login_as, db, fixed_clock):
    owner = login_as("가온")
    learner = login_as("나래")
    a = _subject(db, fixed_clock, "수학")
    b = _subject(db, fixed_clock, "영어")
    _subject(db, fixed_clock, "과학")
    add_task(db, a, "하나", "2026-11-03")
    add_task(db, a, "둘", "2026-11-03")
    add_task(db, b, "셋", "2026-11-05", "submitted")
    text = owner.get("/subjects").text
    assert "확인해 줄 것 1" in text and "지금 할 것" not in text
    text = learner.get("/subjects").text
    assert "지금 할 것 2" in text and "확인해 줄 것" not in text
    assert "배우기 · 학생" in text
    # a subject with both shows only the "now" tag; one with neither shows no tag
    add_task(db, a, "넷", "2026-11-05", "submitted", user="가온")
    html = owner.get("/subjects").text
    assert html.count("확인해 줄 것 1") == 1
    assert html.count('class="tag ') == 1


def test_counts_use_one_query_whatever_the_subject_count(login_as, db, fixed_clock):
    login_as("가온")
    login_as("나래")
    for n in range(5):
        sid = _subject(db, fixed_clock, f"과목{n}")
        add_task(db, sid, f"할{n}", "2026-11-03")
    day = local_today(fixed_clock, "Asia/Seoul")
    counting = Counting(db)
    counts = subject_counts(counting, uid(db, "나래"), day)  # type: ignore[arg-type]
    assert counting.calls == 1
    assert len(counts) == 5 and all(v == (1, 0) for v in counts.values())
    one = Counting(db)
    subject_counts(one, uid(db, "가온"), day)  # type: ignore[arg-type]
    assert one.calls == 1


def test_archived_subjects_are_folded_in_details(login_as, db, fixed_clock):
    c = login_as("가온")
    login_as("나래")
    sid = _subject(db, fixed_clock, "옛날")
    live = _subject(db, fixed_clock, "지금")
    service.archive_subject(db, fixed_clock, sid)
    text = c.get("/subjects").text
    fold = text.index('<details class="fold">')
    assert fold < text.index("옛날") and text.index("지금") < fold
    assert " open" not in text[fold : fold + 30]
    assert f"/subjects/{live}" in text[:fold]


def test_today_has_two_groups_and_all_tasks_card_last(login_as, db, fixed_clock):
    owner = login_as("가온")
    learner = login_as("나래")
    sid = _subject(db, fixed_clock, "수학")
    add_task(db, sid, "오늘일", "2026-11-03")
    add_task(db, sid, "나래글", "2026-11-05", "submitted")
    add_task(db, sid, "나중일", "2026-11-20")
    ensure_assignments(db, fixed_clock, uid(db, "나래"))
    text = learner.get("/").text
    assert text.count('class="group-title"') == 2
    assert "나중일" not in text and "수학" in text
    text = owner.get("/").text
    assert text.count('class="group-title"') == 2 and "나래" in text and "수학" in text
    assert text.rindex("할 일 전체") > text.rindex("나래글")
    assert 'href="/tasks"' in text[text.rindex('class="card"') :]


def test_together_subject_second_line_without_chevron(login_as, db, fixed_clock):
    owner = login_as("가온")
    service.create_subject(db, fixed_clock, uid(db, "가온"), "산책", "together", "helper")
    text = owner.get("/subjects").text
    assert '<span class="row-sub">함께 하기</span>' in text
    assert "배우기 ·" not in text and "chevron" not in text and "subject-icon" in text


def test_today_all_tasks_link_is_outside_card_and_shown_when_empty(login_as, db, fixed_clock):
    login_as("가온")
    c = login_as("나래")
    text = c.get("/").text
    link = text.index('class="link-all"')
    assert "할 일 전체 보기" in text[link:]
    assert text.rfind("</section>", 0, link) >= text.rfind("<section", 0, link)

    sid = _subject(db, fixed_clock, "수학")
    add_task(db, sid, "오늘일", "2026-11-03")
    ensure_assignments(db, fixed_clock, uid(db, "나래"))
    text = c.get("/").text
    assert "row-stripe" in text
    assert text.rindex("</section>") < text.index('class="link-all"')


def test_my_subject_rows_have_no_stripe(login_as, db, fixed_clock):
    c = login_as("가온")
    login_as("나래")
    _subject(db, fixed_clock, "수학")
    assert "row-stripe" not in c.get("/subjects").text


def test_member_count_excludes_left_and_includes_me(login_as, db, fixed_clock):
    login_as("가온")
    login_as("나래")
    shared = _subject(db, fixed_clock, "수학")
    alone = service.create_subject(db, fixed_clock, uid(db, "가온"), "혼자", "learn", "helper")[
        "id"
    ]
    gone = _subject(db, fixed_clock, "영어")
    members.leave_subject(db, fixed_clock, gone, uid(db, "나래"))
    counts = {r["id"]: r["member_count"] for r in list_user_subjects(db, uid(db, "가온"))}
    assert counts == {shared: 2, alone: 1, gone: 1}


def test_list_user_subjects_uses_one_query(login_as, db, fixed_clock):
    login_as("가온")
    login_as("나래")
    for n in range(5):
        _subject(db, fixed_clock, f"과목{n}")
    counting = Counting(db)
    rows = list_user_subjects(counting, uid(db, "가온"))  # type: ignore[arg-type]
    assert counting.calls == 1 and len(rows) == 5
    assert [r["id"] for r in rows] == sorted((r["id"] for r in rows), reverse=True)


def test_subject_rows_have_icons_and_hide_count_when_alone(login_as, db, fixed_clock):
    owner = login_as("가온")
    service.create_subject(db, fixed_clock, uid(db, "가온"), "산책", "together", "helper")
    text = owner.get("/subjects").text
    assert 'class="subject-icon"' in text and 'aria-hidden="true"' in text
    assert "명" not in text.split('class="row-sub"')[1].split("</span>")[0]


def test_tag_is_empty_without_tag(login_as, db, fixed_clock):
    c = login_as("가온")
    login_as("나래")
    _subject(db, fixed_clock, "수학")
    assert '<span class="subject-tag"></span>' in c.get("/subjects").text


def test_icons_differ_by_kind_and_member_count_in_each_language(login_as, db, fixed_clock):
    c = login_as("가온")
    login_as("나래")
    login_as("다온")
    sids = {}
    for kind in ("learn", "solo", "together"):
        sids[kind] = service.create_subject(db, fixed_clock, uid(db, "가온"), kind, kind, "helper")[
            "id"
        ]
    for kind in ("learn", "together"):
        members.add_member(db, fixed_clock, sids[kind], uid(db, "나래"), "learner")
        members.add_member(db, fixed_clock, sids[kind], uid(db, "다온"), "learner")
    html = c.get("/subjects").text
    assert html.count("subject-icon") == 3
    icons = re.findall(r'<span class="subject-icon">(.*?)</span>', html, re.S)
    assert len(icons) == 3 and len(set(icons)) == 3
    assert all('aria-hidden="true"' in i for i in icons)
    assert "배우기 · " in html and "· 3명" in html
    assert html.count("명") >= 2
    for lang, expected in (("zh", "3人"), ("en", "3 people")):
        db.execute("UPDATE users SET lang = ? WHERE id = ?", [lang, uid(db, "가온")])
        assert expected in c.get("/subjects").text


def test_archived_row_has_gray_icon(login_as, db, fixed_clock):
    c = login_as("가온")
    login_as("나래")
    sid = _subject(db, fixed_clock, "옛날")
    service.archive_subject(db, fixed_clock, sid)
    assert "subject-icon subject-icon-gray" in c.get("/subjects").text


def test_icon_paths_match_issue_and_left_member_not_counted(login_as, db, fixed_clock):
    c = login_as("가온")
    login_as("나래")
    login_as("다온")
    for kind in ("learn", "solo", "together"):
        service.create_subject(db, fixed_clock, uid(db, "가온"), kind, kind, "helper")
    html = c.get("/subjects").text
    assert (
        "M12 6c-2-1.6-5-2-8-1.6v13.2c3-.4 6 0 8 1.6 2-1.6 5-2 8-1.6V4.4C17 4 14 4.4 12 6z" in html
    )
    assert '<circle cx="12" cy="8" r="3.6"/><path d="M5 19.5c0-3.6 3.2-6 7-6s7 2.4 7 6"/>' in html
    assert '<path d="M17.6 14.2c2 .7 3.4 2.4 3.4 4.8"/>' in html
    assert '<circle cx="9" cy="8.5" r="3.2"/>' in html
    sid = _subject(db, fixed_clock, "수학")
    members.add_member(db, fixed_clock, sid, uid(db, "다온"), "learner")
    assert "· 3명" in c.get("/subjects").text
    members.leave_subject(db, fixed_clock, sid, uid(db, "다온"))
    text = c.get("/subjects").text
    assert "· 2명" in text and "· 3명" not in text
