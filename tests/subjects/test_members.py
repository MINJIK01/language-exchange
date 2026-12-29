from datetime import timedelta

import pytest

from app.auth.service import create_user
from app.subjects.members import (
    CreatorCannotLeave,
    NotACandidate,
    NotCreator,
    add_candidate,
    add_member,
    leave_subject,
    list_candidates,
    list_members,
    member_role,
    remove_member,
)
from app.subjects.service import (
    SubjectArchived,
    SubjectNotFound,
    archive_subject,
    create_subject,
)


def _user(db, clock, name):
    return int(create_user(db, clock, name, "password1")["id"])


@pytest.fixture
def world(db, fixed_clock):
    owner = _user(db, fixed_clock, "가온")
    friend = _user(db, fixed_clock, "나래")
    stranger = _user(db, fixed_clock, "다온")
    return owner, friend, stranger


def _invite(db, clock, subject_id, expires=timedelta(days=1)):
    now = clock.now()
    db.execute(
        "INSERT INTO subject_invites (subject_id, token_hash, role, created_at, expires_at)"
        " VALUES (?, ?, 'learner', ?, ?)",
        (
            subject_id,
            f"h{subject_id}{len(db.execute('SELECT id FROM subject_invites').rows)}",
            now.isoformat(),
            (now + expires).isoformat(),
        ),
    )


def _live(db, subject_id):
    return db.execute(
        "SELECT id FROM subject_invites WHERE subject_id = ? AND revoked_at IS NULL",
        (subject_id,),
    ).rows


@pytest.mark.parametrize(
    ("kind", "chosen", "role"),
    [
        ("learn", "learner", "learner"),
        ("learn", "helper", "helper"),
        ("solo", None, "helper"),
        ("together", "helper", "learner"),
    ],
)
def test_member_role(kind, chosen, role):
    assert member_role(kind, chosen) == role


def test_rejoin_reuses_row(db, fixed_clock, world):
    owner, friend, _ = world
    s = create_subject(db, fixed_clock, owner, "영어", "learn", "helper")
    add_member(db, fixed_clock, s["id"], friend, "learner")
    leave_subject(db, fixed_clock, s["id"], friend)
    add_member(db, fixed_clock, s["id"], friend, "helper")
    rows = db.execute("SELECT * FROM subject_members WHERE user_id = ?", (friend,)).rows
    assert len(rows) == 1
    assert rows[0]["left_at"] is None
    assert rows[0]["role"] == "helper"


def test_add_existing_keeps_role(db, fixed_clock, world):
    owner, friend, _ = world
    s = create_subject(db, fixed_clock, owner, "영어", "learn", "helper")
    add_member(db, fixed_clock, s["id"], friend, "learner")
    add_member(db, fixed_clock, s["id"], friend, "helper")
    assert [m["role"] for m in list_members(db, s["id"])] == ["helper", "learner"]


def test_remove_revokes_only_this_subjects_invites(db, fixed_clock, world):
    owner, friend, _ = world
    s = create_subject(db, fixed_clock, owner, "영어", "together")
    other = create_subject(db, fixed_clock, owner, "중국어", "together")
    add_member(db, fixed_clock, s["id"], friend, "learner")
    _invite(db, fixed_clock, s["id"])
    _invite(db, fixed_clock, s["id"])
    _invite(db, fixed_clock, other["id"])
    remove_member(db, fixed_clock, s["id"], owner, friend)
    assert _live(db, s["id"]) == []
    assert len(_live(db, other["id"])) == 1
    assert [m["name"] for m in list_members(db, s["id"])] == ["가온"]


def test_only_creator_removes(db, fixed_clock, world):
    owner, friend, stranger = world
    s = create_subject(db, fixed_clock, owner, "영어", "together")
    add_member(db, fixed_clock, s["id"], friend, "learner")
    add_member(db, fixed_clock, s["id"], stranger, "learner")
    with pytest.raises(NotCreator):
        remove_member(db, fixed_clock, s["id"], friend, stranger)


def test_creator_cannot_leave(db, fixed_clock, world):
    owner, _, _ = world
    s = create_subject(db, fixed_clock, owner, "영어", "together")
    with pytest.raises(CreatorCannotLeave):
        leave_subject(db, fixed_clock, s["id"], owner)
    with pytest.raises(CreatorCannotLeave):
        remove_member(db, fixed_clock, s["id"], owner, owner)


def test_candidates(db, fixed_clock, world):
    owner, friend, stranger = world
    shared = create_subject(db, fixed_clock, owner, "영어", "together")
    add_member(db, fixed_clock, shared["id"], friend, "learner")
    target = create_subject(db, fixed_clock, owner, "중국어", "together")
    assert [c["id"] for c in list_candidates(db, target["id"], owner)] == [friend]
    add_member(db, fixed_clock, target["id"], friend, "learner")
    assert list_candidates(db, target["id"], owner) == []


def test_archived_only_not_candidate(db, fixed_clock, world):
    owner, friend, _ = world
    shared = create_subject(db, fixed_clock, owner, "영어", "together")
    add_member(db, fixed_clock, shared["id"], friend, "learner")
    archive_subject(db, fixed_clock, shared["id"])
    target = create_subject(db, fixed_clock, owner, "중국어", "together")
    assert list_candidates(db, target["id"], owner) == []


def test_add_candidate_rejects_non_candidate(db, fixed_clock, world):
    owner, friend, stranger = world
    shared = create_subject(db, fixed_clock, owner, "영어", "together")
    add_member(db, fixed_clock, shared["id"], friend, "learner")
    target = create_subject(db, fixed_clock, owner, "중국어", "together")
    with pytest.raises(NotACandidate):
        add_candidate(db, fixed_clock, target["id"], owner, stranger, "learner")
    add_candidate(db, fixed_clock, target["id"], owner, friend, "learner")
    assert len(list_members(db, target["id"])) == 2


def test_add_member_rejects_archived_subject(db, fixed_clock, world):
    owner, friend, _ = world
    s = create_subject(db, fixed_clock, owner, "영어", "together")
    add_member(db, fixed_clock, s["id"], friend, "learner")
    leave_subject(db, fixed_clock, s["id"], friend)
    archive_subject(db, fixed_clock, s["id"])
    before = db.execute("SELECT * FROM subject_members ORDER BY id").rows
    with pytest.raises(SubjectArchived):
        add_member(db, fixed_clock, s["id"], friend, "helper")
    with pytest.raises(SubjectArchived):
        add_member(db, fixed_clock, s["id"], _user(db, fixed_clock, "라온"), "learner")
    assert db.execute("SELECT * FROM subject_members ORDER BY id").rows == before


def test_add_member_rejects_missing_subject(db, fixed_clock, world):
    _, friend, _ = world
    with pytest.raises(SubjectNotFound):
        add_member(db, fixed_clock, 9999, friend, "learner")
    assert db.execute("SELECT id FROM subject_members").rows == []


def test_remove_and_leave_reject_archived_subject(db, fixed_clock, world):
    owner, friend, _ = world
    s = create_subject(db, fixed_clock, owner, "영어", "together")
    add_member(db, fixed_clock, s["id"], friend, "learner")
    _invite(db, fixed_clock, s["id"])
    archive_subject(db, fixed_clock, s["id"])
    with pytest.raises(SubjectArchived):
        remove_member(db, fixed_clock, s["id"], owner, friend)
    with pytest.raises(SubjectArchived):
        leave_subject(db, fixed_clock, s["id"], friend)
    assert len(_live(db, s["id"])) == 1
    assert [m["name"] for m in list_members(db, s["id"])] == ["가온", "나래"]
