import pytest

from app.auth import service as auth
from app.subjects import members, service
from app.subjects.routes import role_label_key


def make(db, clock, owner, name="수학", kind="learn", role="helper"):
    return service.create_subject(db, clock, owner, name, kind, role)


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def test_role_labels_by_kind():
    assert role_label_key("learn", "helper") == "subjects.role.teacher"
    assert role_label_key("solo", "helper") == "subjects.role.supervisor"
    assert role_label_key("together", "learner") == "subjects.role.learner"


def test_list_shows_name_kind_role_and_archived_apart(login_as, db, fixed_clock):
    c = login_as()
    me = uid(db, "가온")
    make(db, fixed_clock, me, "수학", "learn", "helper")
    old = make(db, fixed_clock, me, "옛날", "solo")
    service.archive_subject(db, fixed_clock, old["id"])
    r = c.get("/subjects")
    assert r.status_code == 200
    assert "수학" in r.text and "선생" in r.text and "배우기" in r.text
    assert "tag-gray" in r.text
    assert "tag-blue" not in r.text and "tag-green" not in r.text
    assert r.text.index("보관한 과목") < r.text.index("옛날")
    assert r.text.index("수학") < r.text.index("보관한 과목")
    assert 'href="/subjects/new"' in r.text


def test_list_shows_full_40_char_name(login_as, db, fixed_clock):
    c = login_as()
    name = "가" * 40
    make(db, fixed_clock, uid(db, "가온"), name)
    r = c.get("/subjects")
    assert f">{name}</span>" in r.text


def test_list_requires_login(client):
    assert client.get("/subjects", follow_redirects=False).status_code == 303


def test_create_redirects_to_detail_with_notice(login_as, db):
    c = login_as()
    r = c.post("/subjects/new", data={"name": " 영어 ", "kind": "learn", "role": "helper"})
    assert r.status_code == 200 and r.history[0].status_code == 303
    assert 'class="notice"' in r.text and "영어" in r.text
    row = db.execute("SELECT * FROM subject_members").rows[0]
    assert row["role"] == "helper"


def test_create_invalid_name_keeps_input(login_as, db):
    c = login_as()
    r = c.post("/subjects/new", data={"name": "   ", "kind": "solo", "role": "learner"})
    assert r.status_code == 400 and 'class="error"' in r.text
    r = c.post("/subjects/new", data={"name": "가" * 41, "kind": "together", "role": "learner"})
    assert r.status_code == 400 and "가" * 41 in r.text
    assert '<option value="together" selected>' in r.text
    assert db.execute("SELECT id FROM subjects").rows == []


def test_create_invalid_kind(login_as, db):
    c = login_as()
    r = c.post("/subjects/new", data={"name": "수학", "kind": "x", "role": "learner"})
    assert r.status_code == 400 and 'class="error"' in r.text and "수학" in r.text


def test_detail_lists_members_with_kind_roles(login_as, db, fixed_clock):
    c = login_as()
    auth.create_user(db, fixed_clock, "나래", "password1")
    s = make(db, fixed_clock, uid(db, "가온"), "혼공", "solo")
    members.add_member(db, fixed_clock, s["id"], uid(db, "나래"), "helper")
    r = c.get(f"/subjects/{s['id']}?tab=members")
    assert r.status_code == 200
    assert "나래" in r.text and "감독" in r.text and "학생" in r.text
    assert f'action="/subjects/{s["id"]}/rename"' not in r.text
    assert f'href="/subjects/{s["id"]}/manage"' in r.text
    assert "/leave" not in r.text


def test_manage_page_sections_in_order(login_as, db, fixed_clock):
    c = login_as()
    s = make(db, fixed_clock, uid(db, "가온"))
    auth.create_user(db, fixed_clock, "나래", "password1")
    members.add_member(db, fixed_clock, s["id"], uid(db, "나래"), "learner")
    auth.create_user(db, fixed_clock, "다솜", "password1")
    other = make(db, fixed_clock, uid(db, "가온"), "과학")
    members.add_member(db, fixed_clock, other["id"], uid(db, "다솜"), "learner")
    r = c.get(f"/subjects/{s['id']}/manage")
    assert r.status_code == 200
    t = r.text
    marks = [
        f'action="/subjects/{s["id"]}/invites"',
        f'action="/subjects/{s["id"]}/members"',
        f"/members/{uid(db, '나래')}/remove",
        f'action="/subjects/{s["id"]}/rename"',
        f'href="/subjects/{s["id"]}/archive"',
    ]
    pos = [t.index(m) for m in marks]
    assert pos == sorted(pos)
    assert f'href="/subjects/{s["id"]}"' in t


def test_manage_page_hidden_from_non_creator_and_strangers(login_as, db, fixed_clock):
    c = login_as()
    auth.create_user(db, fixed_clock, "나래", "password1")
    s = make(db, fixed_clock, uid(db, "나래"))
    members.add_member(db, fixed_clock, s["id"], uid(db, "가온"), "learner")
    assert c.get(f"/subjects/{s['id']}/manage").status_code == 404
    assert c.get(f"/subjects/{s['id']}?tab=members").text.count(f"/subjects/{s['id']}/leave") == 1
    members.leave_subject(db, fixed_clock, s["id"], uid(db, "가온"))
    assert c.get(f"/subjects/{s['id']}/manage").status_code == 404
    assert c.get("/subjects/999/manage").status_code == 404


def test_manage_page_archived_only_unarchive(login_as, db, fixed_clock):
    c = login_as()
    s = make(db, fixed_clock, uid(db, "가온"))
    service.archive_subject(db, fixed_clock, s["id"])
    r = c.get(f"/subjects/{s['id']}/manage")
    assert r.status_code == 200
    assert f'href="/subjects/{s["id"]}/unarchive"' in r.text
    for gone in ("/rename", "/invites", "/members", '/archive"'):
        assert gone not in r.text


def test_rename_by_creator(login_as, db, fixed_clock):
    c = login_as()
    s = make(db, fixed_clock, uid(db, "가온"))
    r = c.post(f"/subjects/{s['id']}/rename", data={"name": "과학"})
    assert 'class="notice"' in r.text
    assert service.get_subject(db, s["id"])["name"] == "과학"


def test_rename_invalid_keeps_input(login_as, db, fixed_clock):
    c = login_as()
    s = make(db, fixed_clock, uid(db, "가온"))
    r = c.post(f"/subjects/{s['id']}/rename", data={"name": "  "})
    assert r.status_code == 400 and 'class="error"' in r.text
    r = c.post(f"/subjects/{s['id']}/rename", data={"name": "나" * 41})
    assert r.status_code == 400 and 'value="' + "나" * 41 in r.text
    assert service.get_subject(db, s["id"])["name"] == "수학"


def test_rename_archived_is_409(login_as, db, fixed_clock):
    c = login_as()
    s = make(db, fixed_clock, uid(db, "가온"))
    service.archive_subject(db, fixed_clock, s["id"])
    assert c.post(f"/subjects/{s['id']}/rename", data={"name": "과학"}).status_code == 409


def test_non_creator_member_gets_404_and_no_change(login_as, db, fixed_clock):
    owner = login_as("가온")
    other = login_as("나래")
    s = make(db, fixed_clock, uid(db, "가온"))
    members.add_member(db, fixed_clock, s["id"], uid(db, "나래"), "learner")
    assert other.get(f"/subjects/{s['id']}").status_code == 200
    assert "rename" not in other.get(f"/subjects/{s['id']}").text
    assert other.post(f"/subjects/{s['id']}/rename", data={"name": "해킹"}).status_code == 404
    assert service.get_subject(db, s["id"])["name"] == "수학"
    assert owner.get(f"/subjects/{s['id']}").status_code == 200


@pytest.mark.parametrize("state", ["outsider", "left", "removed"])
def test_non_participants_get_404(login_as, db, fixed_clock, state):
    login_as("가온")
    other = login_as("나래")
    s = make(db, fixed_clock, uid(db, "가온"))
    if state != "outsider":
        members.add_member(db, fixed_clock, s["id"], uid(db, "나래"), "learner")
        if state == "left":
            members.leave_subject(db, fixed_clock, s["id"], uid(db, "나래"))
        else:
            members.remove_member(db, fixed_clock, s["id"], uid(db, "가온"), uid(db, "나래"))
    assert other.get(f"/subjects/{s['id']}").status_code == 404
    assert other.post(f"/subjects/{s['id']}/rename", data={"name": "해킹"}).status_code == 404
    assert service.get_subject(db, s["id"])["name"] == "수학"
    assert other.get("/subjects/999").status_code == 404
    assert other.get("/subjects/abc").status_code == 404


@pytest.mark.parametrize(("exc", "code"), [("SubjectArchived", 409), ("SubjectNotFound", 404)])
def test_rename_race_maps_service_errors(login_as, db, fixed_clock, monkeypatch, exc, code):
    c = login_as()
    s = make(db, fixed_clock, uid(db, "가온"))

    def boom(*args, **kwargs):
        raise getattr(service, exc)()

    monkeypatch.setattr(service, "rename_subject", boom)
    assert c.post(f"/subjects/{s['id']}/rename", data={"name": "과학"}).status_code == code
