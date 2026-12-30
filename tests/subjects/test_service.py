import pytest

from app.auth.service import InvalidName, create_user
from app.subjects import service
from app.subjects.service import (
    InvalidKind,
    SubjectArchived,
    archive_subject,
    create_subject,
    rename_subject,
    unarchive_subject,
)


@pytest.fixture
def uid(db, fixed_clock):
    return int(create_user(db, fixed_clock, "가온", "password1")["id"])


def _role(db, subject_id):
    return db.execute("SELECT role FROM subject_members WHERE subject_id = ?", (subject_id,)).rows[
        0
    ]["role"]


def test_tables_exist(db):
    names = {
        r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").rows
    }
    assert {"subjects", "subject_members", "subject_invites"} <= names


@pytest.mark.parametrize("name", ["", "   ", "a" * 41, " " + "a" * 41 + " "])
def test_bad_name_rejected(db, fixed_clock, uid, name):
    with pytest.raises(InvalidName):
        create_subject(db, fixed_clock, uid, name, "solo")


@pytest.mark.parametrize("name", ["a", " a ", "a" * 40])
def test_good_name_accepted(db, fixed_clock, uid, name):
    assert create_subject(db, fixed_clock, uid, name, "solo")["name"] == name.strip()


def test_same_name_twice(db, fixed_clock, uid):
    a = create_subject(db, fixed_clock, uid, "영어", "solo")
    b = create_subject(db, fixed_clock, uid, "영어", "solo")
    assert a["id"] != b["id"]


@pytest.mark.parametrize(
    ("kind", "chosen", "stored"),
    [
        ("learn", "learner", "learner"),
        ("learn", "helper", "helper"),
        ("solo", "helper", "learner"),
        ("solo", None, "learner"),
        ("together", "helper", "learner"),
        ("together", None, "learner"),
    ],
)
def test_creator_role(db, fixed_clock, uid, kind, chosen, stored):
    s = create_subject(db, fixed_clock, uid, "중국어", kind, chosen)
    assert _role(db, s["id"]) == stored


def test_bad_kind_rejected(db, fixed_clock, uid):
    with pytest.raises(InvalidKind):
        create_subject(db, fixed_clock, uid, "중국어", "bogus")
    assert db.execute("SELECT id FROM subjects").rows == []


def test_member_failure_leaves_no_subject(db, fixed_clock, uid, monkeypatch):
    monkeypatch.setattr(service, "creator_role", lambda kind, role: "bogus")
    with pytest.raises(Exception):  # noqa: B017
        create_subject(db, fixed_clock, uid, "영어", "solo")
    assert db.execute("SELECT id FROM subjects").rows == []


def test_rename_and_archive(db, fixed_clock, uid):
    s = create_subject(db, fixed_clock, uid, "영어", "solo")
    assert rename_subject(db, int(s["id"]), " 영어회화 ")["name"] == "영어회화"
    archive_subject(db, fixed_clock, int(s["id"]))
    with pytest.raises(SubjectArchived):
        rename_subject(db, int(s["id"]), "다른 이름")
    unarchive_subject(db, fixed_clock, int(s["id"]))
    assert rename_subject(db, int(s["id"]), "다른 이름")["name"] == "다른 이름"


@pytest.mark.parametrize("name", ["✈️ 여행 중국어", "영어 ✏️", "👩‍💻 코딩"])
def test_emoji_name_accepted(db, fixed_clock, uid, name):
    assert create_subject(db, fixed_clock, uid, name, "solo")["name"] == name


@pytest.mark.parametrize("name", ["️", "‍", "​", "토익\n900"])
def test_invisible_name_rejected(db, fixed_clock, uid, name):
    with pytest.raises(InvalidName):
        create_subject(db, fixed_clock, uid, name, "solo")


def test_user_name_still_rejects_variation_selector(db, fixed_clock):
    with pytest.raises(InvalidName):
        create_user(db, fixed_clock, "가온️", "password1")
