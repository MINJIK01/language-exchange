"""Non-creators get 404 on the manage screen and every manage URL, and nothing changes."""

import pytest

from app.subjects import invites, members, service

REQUESTERS = ("participant", "left", "removed", "stranger")


def uid(db, name):
    return db.execute("SELECT id FROM users WHERE name = ?", (name,)).rows[0]["id"]


def snapshot(db):
    return tuple(
        db.execute(f"SELECT * FROM {table} ORDER BY id").rows
        for table in ("subjects", "subject_members", "subject_invites")
    )


@pytest.fixture(params=[False, True], ids=["active", "archived"])
def world(request, login_as, db, fixed_clock):
    owner = login_as("가온")
    clients = {
        "participant": login_as("나래"),
        "left": login_as("다솜"),
        "removed": login_as("라온"),
        "stranger": login_as("마루"),
    }
    owner_id = uid(db, "가온")
    subject = service.create_subject(db, fixed_clock, owner_id, "수학", "learn", "helper")
    sid = subject["id"]
    for name in ("나래", "다솜", "라온"):
        members.add_member(db, fixed_clock, sid, uid(db, name), "learner")
    assert clients["left"].post(f"/subjects/{sid}/leave").status_code == 200
    assert owner.post(f"/subjects/{sid}/members/{uid(db, '라온')}/remove").status_code == 200
    _, invite = invites.create_invite(db, fixed_clock, sid, "learner")
    if request.param:
        service.archive_subject(db, fixed_clock, sid)
    return clients, sid, int(invite["id"]), {n: uid(db, n) for n in ("나래", "다솜", "라온")}


def manage_requests(sid, invite_id, target):
    base = f"/subjects/{sid}"
    return [
        ("get", f"{base}/manage", None),
        ("post", f"{base}/rename", {"name": "새 이름"}),
        ("post", f"{base}/invites", {"role": "learner"}),
        ("post", f"{base}/invites/{invite_id}/revoke", None),
        ("post", f"{base}/members", {"user_id": target, "role": "learner"}),
        ("get", f"{base}/members/{target}/remove", None),
        ("post", f"{base}/members/{target}/remove", None),
        ("get", f"{base}/archive", None),
        ("post", f"{base}/archive", None),
        ("get", f"{base}/unarchive", None),
        ("post", f"{base}/unarchive", None),
    ]


@pytest.mark.parametrize("who", REQUESTERS)
def test_non_creator_gets_404_and_nothing_changes(world, db, who):
    clients, sid, invite_id, ids = world
    client = clients[who]
    before = snapshot(db)
    for target in (ids["나래"], ids["다솜"]):
        for method, path, data in manage_requests(sid, invite_id, target):
            r = getattr(client, method)(path, data=data) if data else getattr(client, method)(path)
            assert r.status_code == 404, (who, method, path, r.status_code)
            assert snapshot(db) == before, (who, method, path)
