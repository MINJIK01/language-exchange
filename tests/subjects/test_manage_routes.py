from app.subjects import members, service


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def setup(login_as, db, clock, kind="learn"):
    owner = login_as("가온")
    other = login_as("나래")
    third = login_as("다솜")
    outsider = login_as("라온")
    o, n, d, r = (uid(db, x) for x in ("가온", "나래", "다솜", "라온"))
    s = service.create_subject(db, clock, o, "수학", kind, "helper")
    members.add_member(db, clock, s["id"], n, "learner")
    # 다솜 shares another subject with the owner, so is a candidate
    s2 = service.create_subject(db, clock, o, "영어", "together")
    members.add_member(db, clock, s2["id"], d, "learner")
    return owner, other, third, outsider, s["id"], (o, n, d, r)


def snapshot(db):
    return (
        db.execute("SELECT * FROM subject_members ORDER BY id").rows,
        db.execute("SELECT * FROM subjects ORDER BY id").rows,
    )


def test_add_candidate_with_role(login_as, db, fixed_clock):
    owner, _, _, _, sid, (_, _, d, _) = setup(login_as, db, fixed_clock)
    page = owner.get(f"/subjects/{sid}/manage")
    assert "다솜" in page.text and 'name="role"' in page.text
    r = owner.post(f"/subjects/{sid}/members", data={"user_id": d, "role": "helper"})
    assert r.status_code == 200
    row = db.execute("SELECT role FROM subject_members WHERE subject_id=? AND user_id=?", (sid, d))
    assert row.rows[0]["role"] == "helper"


def test_add_rejects_non_candidate_and_non_creator(login_as, db, fixed_clock):
    owner, other, _, _, sid, (_, n, d, r) = setup(login_as, db, fixed_clock)
    before = snapshot(db)
    assert (
        owner.post(f"/subjects/{sid}/members", data={"user_id": r, "role": "learner"}).status_code
        == 404
    )
    assert (
        owner.post(f"/subjects/{sid}/members", data={"user_id": "x", "role": "learner"}).status_code
        == 404
    )
    assert (
        other.post(f"/subjects/{sid}/members", data={"user_id": d, "role": "learner"}).status_code
        == 404
    )
    assert snapshot(db) == before


def test_confirm_get_changes_nothing_and_post_removes(login_as, db, fixed_clock):
    owner, other, _, _, sid, (_, n, _, _) = setup(login_as, db, fixed_clock)
    before = snapshot(db)
    for path in ("archive", f"members/{n}/remove"):
        r = owner.get(f"/subjects/{sid}/{path}")
        assert r.status_code == 200 and "<form" in r.text
    assert snapshot(db) == before
    other_get = other.get(f"/subjects/{sid}/leave")
    assert other_get.status_code == 200 and snapshot(db) == before
    assert owner.post(f"/subjects/{sid}/members/{n}/remove").status_code == 200
    row = db.execute("SELECT left_at FROM subject_members WHERE user_id = ?", (n,)).rows[0]
    assert row["left_at"] is not None
    assert other.get(f"/subjects/{sid}/leave").status_code == 404
    assert other.post(f"/subjects/{sid}/leave").status_code == 404
    assert other.get(f"/subjects/{sid}").status_code == 404


def test_remove_revokes_invites(login_as, db, fixed_clock):
    owner, _, _, _, sid, (_, n, _, _) = setup(login_as, db, fixed_clock)
    db.execute(
        "INSERT INTO subject_invites (subject_id, token_hash, role, created_at, expires_at)"
        " VALUES (?, 'h', 'learner', '2026-11-02', '2999-01-01')",
        (sid,),
    )
    owner.post(f"/subjects/{sid}/members/{n}/remove")
    assert db.execute("SELECT revoked_at FROM subject_invites").rows[0]["revoked_at"]


def test_non_creator_cannot_manage(login_as, db, fixed_clock):
    owner, other, _, _, sid, (o, n, _, _) = setup(login_as, db, fixed_clock)
    before = snapshot(db)
    for path in ("archive", "unarchive", f"members/{o}/remove", f"members/{n}/remove"):
        assert other.get(f"/subjects/{sid}/{path}").status_code == 404
        assert other.post(f"/subjects/{sid}/{path}").status_code == 404
    assert snapshot(db) == before


def test_creator_cannot_leave_or_be_removed(login_as, db, fixed_clock):
    owner, _, _, _, sid, (o, _, _, _) = setup(login_as, db, fixed_clock)
    assert owner.post(f"/subjects/{sid}/leave").status_code == 404
    assert owner.post(f"/subjects/{sid}/members/{o}/remove").status_code == 404
    assert f"/subjects/{sid}/leave" not in owner.get(f"/subjects/{sid}").text


def test_leave_records_left_at_and_keeps_row(login_as, db, fixed_clock):
    _, other, _, _, sid, (_, n, _, _) = setup(login_as, db, fixed_clock)
    assert other.post(f"/subjects/{sid}/leave").status_code == 200
    rows = db.execute("SELECT left_at FROM subject_members WHERE user_id = ?", (n,)).rows
    assert len(rows) == 1 and rows[0]["left_at"] is not None


def test_archive_is_read_only_and_unarchive_restores(login_as, db, fixed_clock):
    owner, other, _, _, sid, (_, n, d, _) = setup(login_as, db, fixed_clock)
    assert owner.post(f"/subjects/{sid}/archive").status_code == 200
    assert owner.get(f"/subjects/{sid}").status_code == 200
    assert owner.post(f"/subjects/{sid}/rename", data={"name": "새"}).status_code == 409
    assert (
        owner.post(f"/subjects/{sid}/members", data={"user_id": d, "role": "learner"}).status_code
        == 409
    )
    assert owner.post(f"/subjects/{sid}/members/{n}/remove").status_code == 409
    assert owner.post(f"/subjects/{sid}/invites", data={"role": "learner"}).status_code == 409
    assert other.post(f"/subjects/{sid}/leave").status_code == 409
    assert other.post(f"/subjects/{sid}/unarchive").status_code == 404
    assert owner.get(f"/subjects/{sid}/unarchive").status_code == 200
    assert owner.post(f"/subjects/{sid}/unarchive").status_code == 200
    assert owner.post(f"/subjects/{sid}/rename", data={"name": "새"}).status_code == 200
    assert owner.post(f"/subjects/{sid}/invites", data={"role": "learner"}).status_code == 200
    r = owner.post(f"/subjects/{sid}/members", data={"user_id": d, "role": "learner"})
    assert r.status_code == 200
    assert members.list_members(db, sid)[-1]["user_id"] == d


def test_non_candidate_with_bad_role_is_404(login_as, db, fixed_clock):
    owner, _, _, _, sid, _ = setup(login_as, db, fixed_clock)
    r = owner.post(f"/subjects/{sid}/members", data={"user_id": "999", "role": "zzz"})
    assert r.status_code == 404


def test_posts_redirect_to_manage_with_saved(login_as, db, fixed_clock):
    owner, _, _, _, sid, (_, n, d, _) = setup(login_as, db, fixed_clock)
    base = f"/subjects/{sid}"
    manage = f"{base}/manage?saved="
    post = lambda path, **data: owner.post(f"{base}{path}", data=data, follow_redirects=False)  # noqa: E731
    r = post("/rename", name="새 이름")
    assert (r.status_code, r.headers["location"]) == (303, manage + "rename")
    r = post("/members", user_id=d, role="learner")
    assert r.headers["location"] == manage + "member_added"
    r = post(f"/members/{n}/remove")
    assert r.headers["location"] == manage + "member_removed"
    r = post("/invites", role="learner")
    token_page = r.text
    assert "/invite/" in token_page
    invite_id = db.execute("SELECT id FROM subject_invites WHERE subject_id = ?", (sid,)).rows[0][
        "id"
    ]
    r = post(f"/invites/{invite_id}/revoke")
    assert r.headers["location"] == manage + "invite_revoked"
    r = post("/archive")
    assert r.headers["location"] == manage + "archived"
    r = post("/unarchive")
    assert r.headers["location"] == manage + "unarchived"


def test_leave_redirects_to_list(login_as, db, fixed_clock):
    _, other, _, _, sid, _ = setup(login_as, db, fixed_clock)
    r = other.post(f"/subjects/{sid}/leave", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/subjects")


def test_manage_notice_only_for_known_values(login_as, db, fixed_clock):
    owner, _, _, _, sid, _ = setup(login_as, db, fixed_clock)
    for key in (
        "rename",
        "member_added",
        "member_removed",
        "invite_revoked",
        "archived",
        "unarchived",
    ):
        page = owner.get(f"/subjects/{sid}/manage?saved={key}").text
        assert page.index("<h1>") < page.index('class="notice"') < page.index("<strong>")
    assert 'class="notice"' not in owner.get(f"/subjects/{sid}/manage?saved=xyz").text
    assert 'class="notice"' not in owner.get(f"/subjects/{sid}?saved=rename").text


def test_rename_error_shown_under_title(login_as, db, fixed_clock):
    owner, _, _, _, sid, _ = setup(login_as, db, fixed_clock)
    r = owner.post(f"/subjects/{sid}/rename", data={"name": " "}, follow_redirects=False)
    assert r.status_code == 400
    assert r.text.index("<h1>") < r.text.index('class="error"') < r.text.index("<strong>")
