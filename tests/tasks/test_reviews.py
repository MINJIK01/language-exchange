from datetime import date

import pytest

from app.subjects import members, service
from app.tasks import reviews
from app.tasks.service import create_task


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


@pytest.fixture
def world(login_as, db, fixed_clock):
    writer = login_as("나래")
    reviewer = login_as("가온")
    third = login_as("마루")
    sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "수학", "learn", "helper")["id"]
    members.add_member(db, fixed_clock, sid, uid(db, "나래"), "learner")
    members.add_member(db, fixed_clock, sid, uid(db, "마루"), "learner")
    task = create_task(db, fixed_clock, uid(db, "가온"), sid, "숙제", "", date(2026, 11, 10))
    aid = db.execute(
        "SELECT id FROM task_assignments WHERE task_id = ? AND user_id = ?",
        (task["id"], uid(db, "나래")),
    ).rows[0]["id"]
    return writer, reviewer, third, sid, task["id"], aid


def submit(db, aid, body="<b>글</b>"):
    sub = db.execute(
        "INSERT INTO task_submissions (assignment_id, body, submitted_on, created_at)"
        " VALUES (?, ?, '2026-11-03', '2026-11-03T00:00:00+00:00') RETURNING id",
        (aid, body),
    ).rows[0]["id"]
    db.execute("UPDATE task_assignments SET status = 'submitted' WHERE id = ?", (aid,))
    return sub


def url(sid, tid, sub, action):
    return f"/subjects/{sid}/tasks/{tid}/submissions/{sub}/{action}"


def state(db, aid):
    return db.execute("SELECT status FROM task_assignments WHERE id = ?", (aid,)).rows[0]["status"]


def n_reviews(db):
    return db.execute("SELECT COUNT(*) AS n FROM task_reviews").rows[0]["n"]


def test_approve_stores_reviewer_and_comment_and_shows_after_leaving(world, db, fixed_clock):
    writer, reviewer, third, sid, tid, aid = world
    sub = submit(db, aid)
    r = reviewer.post(
        url(sid, tid, sub, "approve"), data={"comment": "<i>굿</i>"}, follow_redirects=False
    )
    assert r.status_code == 303 and r.headers["location"] == f"/subjects/{sid}/tasks/{tid}"
    assert state(db, aid) == "approved"
    row = db.execute("SELECT * FROM task_reviews").rows[0]
    assert row["reviewer_id"] == uid(db, "가온") and row["comment"] == "<i>굿</i>"
    db.execute(
        "UPDATE subject_members SET left_at = ? WHERE user_id = ?",
        ("2026-11-03T00:00:00+00:00", uid(db, "가온")),
    )
    page = third.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "<strong>가온</strong> · &lt;i&gt;굿&lt;/i&gt;" in page and "<i>" not in page


def test_redo_requires_reason(world, db):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    r = reviewer.post(url(sid, tid, sub, "redo"), data={"comment": " "})
    assert r.status_code == 400 and n_reviews(db) == 0 and state(db, aid) == "submitted"
    r = reviewer.post(url(sid, tid, sub, "redo"), data={"comment": "더"}, follow_redirects=False)
    assert r.status_code == 303 and state(db, aid) == "redo"


@pytest.mark.parametrize("action", ["approve", "redo"])
def test_501_chars_rejected(world, db, action):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    assert (
        reviewer.post(url(sid, tid, sub, action), data={"comment": "가" * 501}).status_code == 400
    )
    assert n_reviews(db) == 0
    ok = reviewer.post(url(sid, tid, sub, action), data={"comment": "가" * 500})
    assert ok.status_code == 200 or n_reviews(db) == 1


@pytest.mark.parametrize("action", ["approve", "redo"])
def test_own_submission_404(world, db, action):
    writer, _, _, sid, tid, aid = world
    sub = submit(db, aid)
    assert writer.post(url(sid, tid, sub, action), data={"comment": "x"}).status_code == 404
    assert n_reviews(db) == 0 and state(db, aid) == "submitted"


@pytest.mark.parametrize("raw", ["abc", "99999999999999999999", "0", "999"])
def test_bad_submission_ids_404(world, db, raw):
    _, reviewer, _, sid, tid, aid = world
    submit(db, aid)
    assert reviewer.post(url(sid, tid, raw, "approve")).status_code == 404


def test_other_subject_or_task_submission_404(world, db, fixed_clock):
    _, reviewer, _, sid, tid, aid = world
    other_sid = service.create_subject(db, fixed_clock, uid(db, "가온"), "영어", "learn", "helper")[
        "id"
    ]
    members.add_member(db, fixed_clock, other_sid, uid(db, "나래"), "learner")
    other = create_task(db, fixed_clock, uid(db, "가온"), other_sid, "다른", "", date(2026, 11, 10))
    oaid = db.execute(
        "SELECT id FROM task_assignments WHERE task_id = ? AND user_id = ?",
        (other["id"], uid(db, "나래")),
    ).rows[0]["id"]
    foreign = submit(db, oaid)
    assert reviewer.post(url(sid, tid, foreign, "approve")).status_code == 404
    assert reviewer.post(url(other_sid, tid, foreign, "approve")).status_code == 404
    assert n_reviews(db) == 0


def test_second_review_changes_nothing_and_shows_notice(world, db):
    _, reviewer, third, sid, tid, aid = world
    sub = submit(db, aid)
    assert reviewer.post(url(sid, tid, sub, "approve"), follow_redirects=False).status_code == 303
    r = third.post(url(sid, tid, sub, "redo"), data={"comment": "이유"})
    assert r.status_code == 409 and 'role="alert"' in r.text
    assert n_reviews(db) == 1 and state(db, aid) == "approved"


def test_older_submission_is_stale(world, db):
    _, reviewer, _, sid, tid, aid = world
    old = submit(db, aid, "옛글")
    submit(db, aid, "새글")
    r = reviewer.post(url(sid, tid, old, "approve"))
    assert r.status_code == 409 and "새글" in r.text
    assert n_reviews(db) == 0 and state(db, aid) == "submitted"


def test_next_external_ignored_and_today_allowed(world, db):
    _, reviewer, third, sid, tid, aid = world
    sub = submit(db, aid)
    r = reviewer.post(
        url(sid, tid, sub, "approve"),
        data={"next": "https://evil.example/"},
        follow_redirects=False,
    )
    assert r.headers["location"] == f"/subjects/{sid}/tasks/{tid}"
    aid2 = db.execute("SELECT id FROM task_assignments WHERE user_id = ?", (uid(db, "마루"),)).rows[
        0
    ]["id"]
    sub2 = submit(db, aid2)
    r = reviewer.post(url(sid, tid, sub2, "approve"), data={"next": "/"}, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_archived_subject_409(world, db, fixed_clock):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    db.execute("UPDATE subjects SET archived_at = ? WHERE id = ?", ("2026-11-03", sid))
    assert reviewer.post(url(sid, tid, sub, "approve")).status_code == 409
    assert n_reviews(db) == 0


def test_forms_visible_before_own_submission_and_invite_hint(world, db, login_as, fixed_clock):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert f"/submissions/{sub}/approve" in page and "&lt;b&gt;글&lt;/b&gt;" in page
    assert "초대하러 가기" not in page
    solo = login_as("다온")
    sid2 = service.create_subject(db, fixed_clock, uid(db, "다온"), "독서", "solo", "helper")["id"]
    t2 = create_task(db, fixed_clock, uid(db, "다온"), sid2, "책", "", date(2026, 11, 10))
    assert "초대하러 가기" in solo.get(f"/subjects/{sid2}/tasks/{t2['id']}").text


def test_review_function_conflict_is_stale(world, db, fixed_clock):
    _, _, _, sid, tid, aid = world
    sub = submit(db, aid)
    reviews.review(db, fixed_clock, uid(db, "가온"), sid, tid, sub, "approve", "")
    with pytest.raises(reviews.Stale):
        reviews.review(db, fixed_clock, uid(db, "마루"), sid, tid, sub, "approve", "")


def test_old_redo_resent_after_new_submission_changes_nothing(world, db):
    _, reviewer, _, sid, tid, aid = world
    old = submit(db, aid, "옛글")
    assert reviewer.post(url(sid, tid, old, "redo"), data={"comment": "더"}).status_code in (
        200,
        303,
    )
    submit(db, aid, "새글")
    r = reviewer.post(url(sid, tid, old, "redo"), data={"comment": "더"})
    assert r.status_code == 409
    assert n_reviews(db) == 1 and state(db, aid) == "submitted"


@pytest.mark.parametrize("action", ["approve", "redo"])
def test_hidden_assignment_submission_404(world, db, fixed_clock, action):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    db.execute(
        "UPDATE subject_members SET left_at = ? WHERE user_id = ?",
        ("2026-11-04T00:00:00+00:00", uid(db, "나래")),
    )
    r = reviewer.post(url(sid, tid, sub, action), data={"comment": "x"})
    assert r.status_code == 404
    assert n_reviews(db) == 0 and state(db, aid) == "submitted"


def test_error_keeps_typed_comment(world, db):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    r = reviewer.post(url(sid, tid, sub, "approve"), data={"comment": "가" * 501})
    assert r.status_code == 400 and "가" * 501 in r.text


def post_submit(client, sid, tid, body):
    return client.post(f"/subjects/{sid}/tasks/{tid}/submit", data={"body": body})


def test_real_submit_review_resubmit_makes_old_form_stale(world, db):
    writer, reviewer, _, sid, tid, aid = world
    assert post_submit(writer, sid, tid, "첫 글").status_code == 200
    first = db.execute("SELECT MAX(id) AS m FROM task_submissions").rows[0]["m"]
    r = reviewer.post(url(sid, tid, first, "redo"), data={"comment": "이유XYZ"})
    assert state(db, aid) == "redo"
    page = writer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "<strong>가온</strong> · 이유XYZ" in page
    assert post_submit(writer, sid, tid, "둘째 글").status_code == 200
    assert state(db, aid) == "submitted"
    r = reviewer.post(url(sid, tid, first, "redo"), data={"comment": "또"})
    assert r.status_code == 409 and state(db, aid) == "submitted" and n_reviews(db) == 1


def test_zero_width_reason_rejected(world, db):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    r = reviewer.post(url(sid, tid, sub, "redo"), data={"comment": "​"})
    assert r.status_code == 400 and state(db, aid) == "submitted"


def test_error_refills_only_failed_form(world, db):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    r = reviewer.post(url(sid, tid, sub, "approve"), data={"comment": "x" * 501})
    assert r.status_code == 400
    assert r.text.count("x" * 501) == 1


def test_others_link_is_clickable_including_past_submissions(world, db):
    _, reviewer, _, sid, tid, aid = world
    old = submit(db, aid, "첫 글")
    db.execute("UPDATE task_submissions SET link = 'https://example.com/old' WHERE id = ?", (old,))
    db.execute("UPDATE task_assignments SET status = 'redo' WHERE id = ?", (aid,))
    new = submit(db, aid, "둘째 글")
    db.execute("UPDATE task_submissions SET link = 'https://example.com/new' WHERE id = ?", (new,))
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    for name in ("old", "new"):
        assert (
            f'<a href="https://example.com/{name}" target="_blank" rel="noopener noreferrer">'
            in page
        )


def test_archived_subject_hides_review_forms_but_keeps_text(world, db):
    _, reviewer, _, sid, tid, aid = world
    sub = submit(db, aid)
    db.execute(
        "INSERT INTO task_reviews (submission_id, reviewer_id, result, comment, created_at)"
        " VALUES (?, ?, 'approved', '한마디예요', '2026-11-03T00:00:00+00:00')",
        (sub, uid(db, "마루")),
    )
    db.execute("UPDATE subjects SET archived_at = ? WHERE id = ?", ("2026-11-03", sid))
    page = reviewer.get(f"/subjects/{sid}/tasks/{tid}").text
    assert "/approve" not in page and "/redo" not in page
    assert "&lt;b&gt;글&lt;/b&gt;" in page and "한마디예요" in page
