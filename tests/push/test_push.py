import dataclasses
import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.push import sender as senders
from app.push import service
from app.push.sender import Subscription

GOOD = "https://fcm.googleapis.com/fcm/send/abc"


class FakeSender:
    def __init__(self, status=201, delay=0.0, error=None):
        self.status, self.delay, self.error = status, delay, error
        self.calls = []

    def send(self, subscription, payload, ttl=86400):
        self.calls.append((subscription, payload))
        if self.delay:
            time.sleep(self.delay)
        if self.error:
            raise self.error
        return self.status


@pytest.fixture
def push_app(settings, fixed_clock):
    keyed = dataclasses.replace(settings, vapid_private_key="x")
    app = create_app(keyed, clock=fixed_clock)
    app.state.push_sender = FakeSender()
    return app


@pytest.fixture
def make_client(push_app):
    from app.auth import service as auth

    def make(name="가온"):
        auth.create_user(push_app.state.db_ready, push_app.state.clock, name, "password1")
        c = TestClient(push_app, raise_server_exceptions=False)
        c.post("/login", data={"name": name, "password": "password1"})
        return c

    from app.core.migrate import apply_migrations

    apply_migrations(push_app.state.db, push_app.state.migrations_dir, push_app.state.clock)
    push_app.state.migrated = True
    push_app.state.db_ready = push_app.state.db
    return make


def body(endpoint=GOOD):
    return {"endpoint": endpoint, "keys": {"p256dh": "BPkey_-1", "auth": "authkey"}}


def rows(app):
    return app.state.db.execute("SELECT * FROM push_devices ORDER BY id").rows


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com.example.com/x",
        "http://fcm.googleapis.com/x",
        "https://user@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "https://fcm.googleapis.com:443/x",
        "https://evilfcm.googleapis.com/x",
        "https://push.apple.com/x",
        "https://x.push.apple.com.evil.com/x",
        "https://fcm.googleapis.com\\@evil.com/x",
        "",
    ],
)
def test_bad_endpoints_rejected(push_app, make_client, endpoint):
    c = make_client()
    assert c.post("/push/devices", json=body(endpoint)).status_code == 400
    assert rows(push_app) == []


@pytest.mark.parametrize(
    "endpoint",
    [
        GOOD,
        "https://web.push.apple.com/x",
        "https://updates.push.services.mozilla.com/wpush/v2/x",
        "https://wns2.notify.windows.com/x",
    ],
)
def test_allowed_hosts_registered(push_app, make_client, endpoint):
    c = make_client()
    r = c.post("/push/devices", json=body(endpoint))
    assert r.status_code == 200 and "device_key" in r.cookies
    assert [d["endpoint"] for d in rows(push_app)] == [endpoint]


def test_without_key_api_is_404(client, login_as):
    c = login_as()
    assert c.post("/push/devices", json=body()).status_code == 404
    assert c.post("/push/test").status_code == 404


def test_requires_login(push_app, make_client):
    make_client()
    anon = TestClient(push_app, raise_server_exceptions=False, follow_redirects=False)
    assert anon.post("/push/devices", json=body()).status_code == 303


def test_other_user_same_endpoint_takes_over(push_app, make_client):
    a, b = make_client("가온"), make_client("나래")
    a.post("/push/devices", json=body())
    b.post("/push/devices", json=body())
    found = rows(push_app)
    assert len(found) == 1
    owner = push_app.state.db.execute("SELECT name FROM users WHERE id = ?", (found[0]["user_id"],))
    assert owner.rows[0]["name"] == "나래"


def test_cookie_device_gets_new_endpoint_on_same_row(push_app, make_client):
    c = make_client()
    c.post("/push/devices", json=body())
    first = rows(push_app)[0]
    c.post("/push/devices", json=body("https://fcm.googleapis.com/fcm/send/new"))
    [second] = rows(push_app)
    assert second["id"] == first["id"] and second["endpoint"].endswith("/new")


def test_eleventh_device_removes_oldest(push_app, make_client):
    c = make_client()
    for i in range(11):
        c.cookies.delete("device_key")
        assert c.post("/push/devices", json=body(f"{GOOD}{i}")).status_code == 200
    ends = [d["endpoint"] for d in rows(push_app)]
    assert len(ends) == 10 and f"{GOOD}0" not in ends and f"{GOOD}10" in ends


def test_unregister_deletes_this_device_only(push_app, make_client):
    c = make_client()
    c.post("/push/devices", json=body())
    other = TestClient(push_app)
    other.cookies.update(c.cookies)  # not logged in: nothing happens
    c.cookies.clear()
    c.post("/login", data={"name": "가온", "password": "password1"})
    c.post("/push/devices", json=body(GOOD + "2"))
    assert len(rows(push_app)) == 2
    assert c.delete("/push/devices").status_code == 200
    assert [d["endpoint"] for d in rows(push_app)] == [GOOD]


def test_prefs(push_app, make_client):
    c = make_client()
    assert c.put("/push/prefs", json={"kind": "comment", "enabled": False}).status_code == 200
    assert c.put("/push/prefs", json={"kind": "comment", "enabled": True}).status_code == 200
    saved = push_app.state.db.execute("SELECT * FROM push_prefs").rows
    assert [(p["kind"], p["enabled"]) for p in saved] == [("comment", 1)]
    assert c.put("/push/prefs", json={"kind": "nope", "enabled": True}).status_code == 400
    assert c.put("/push/prefs", json={"kind": "comment", "enabled": "x"}).status_code == 400


def test_prefs_save_failure_is_error(push_app, make_client, monkeypatch):
    c = make_client()
    from app.core.db import DatabaseError

    def boom(*a, **k):
        raise DatabaseError("x")

    monkeypatch.setattr(service, "set_pref", boom)
    assert c.put("/push/prefs", json={"kind": "comment", "enabled": True}).status_code == 500


def test_test_push_this_device_only_and_rate_limited(push_app, make_client):
    c = make_client()
    assert c.post("/push/test").status_code == 404
    c.post("/push/devices", json=body())
    other = make_client("나래")
    other.post("/push/devices", json=body(GOOD + "2"))
    codes = [c.post("/push/test").status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    sent = {call[0].endpoint for call in push_app.state.push_sender.calls}
    assert sent == {GOOD}


@pytest.mark.parametrize("status,kept", [(404, 0), (410, 0), (500, 1)])
def test_gone_removes_registration(push_app, make_client, status, kept):
    c = make_client()
    c.post("/push/devices", json=body())
    push_app.state.push_sender = FakeSender(status=status)
    assert c.post("/push/test").status_code == 200
    assert len(rows(push_app)) == kept


def test_sender_error_or_slow_still_succeeds(push_app, make_client, monkeypatch, caplog):
    c = make_client()
    c.post("/push/devices", json=body())
    push_app.state.push_sender = FakeSender(error=RuntimeError(GOOD))
    assert c.post("/push/test").status_code == 200
    monkeypatch.setattr(senders, "SEND_TIMEOUT", 0.1)
    push_app.state.push_sender = FakeSender(delay=1.0)
    start = time.monotonic()
    assert c.post("/push/test").status_code == 200
    assert time.monotonic() - start < 0.9
    assert len(rows(push_app)) == 1
    assert "fcm.googleapis.com/fcm" not in caplog.text


def test_logout_deletes_only_this_device(push_app, make_client):
    c = make_client()
    c.post("/push/devices", json=body())
    mine = c.cookies["device_key"]
    c2 = TestClient(push_app, raise_server_exceptions=False)
    c2.post("/login", data={"name": "가온", "password": "password1"})
    c2.post("/push/devices", json=body(GOOD + "2"))
    assert len(rows(push_app)) == 2
    c.post("/logout")
    assert [d["endpoint"] for d in rows(push_app)] == [GOOD + "2"]
    assert mine


def test_logout_with_foreign_or_no_cookie_deletes_nothing(push_app, make_client):
    a, b = make_client("가온"), make_client("나래")
    a.post("/push/devices", json=body())
    b.cookies.set("device_key", a.cookies["device_key"])
    assert b.post("/logout", follow_redirects=False).status_code == 303
    assert len(rows(push_app)) == 1
    c = make_client("다온")
    assert c.post("/logout", follow_redirects=False).status_code == 303
    assert len(rows(push_app)) == 1


def test_password_change_keeps_only_this_device(push_app, make_client):
    c = make_client()
    c.post("/push/devices", json=body())
    c2 = TestClient(push_app, raise_server_exceptions=False)
    c2.post("/login", data={"name": "가온", "password": "password1"})
    c2.post("/push/devices", json=body(GOOD + "2"))
    r = c.post(
        "/me/password",
        data={"current_password": "password1", "new_password": "password22"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert [d["endpoint"] for d in rows(push_app)] == [GOOD]


def test_reset_password_deletes_all(push_app, make_client, monkeypatch):
    from app.auth import reset_password

    c = make_client()
    c.post("/push/devices", json=body())
    other = make_client("나래")
    other.post("/push/devices", json=body(GOOD + "2"))
    answers = iter(["password22", "password22"])
    monkeypatch.setattr("getpass.getpass", lambda _: next(answers))
    code = reset_password.main(["가온"], clock=push_app.state.clock, db=push_app.state.db)
    assert code == 0
    assert [d["endpoint"] for d in rows(push_app)] == [GOOD + "2"]


def test_send_all_never_raises_and_waits_at_most_timeout():
    sub = Subscription(GOOD, "p", "a")
    out = senders.send_all(FakeSender(delay=1.0), [(1, sub)], "x", timeout=0.1)
    assert out == {1: None}
    assert senders.send_all(FakeSender(error=ValueError()), [(1, sub)], "x") == {1: None}
    assert senders.send_all(FakeSender(), [], "x") == {}


@pytest.mark.parametrize(
    "endpoint",
    ["https://a..push.apple.com/x", "https://.push.apple.com/x"],
)
def test_empty_host_label_rejected(endpoint):
    with pytest.raises(service.InvalidSubscription):
        service.validate_endpoint(endpoint)


def test_host_is_stored_lowercase(push_app, make_client):
    c = make_client()
    c.post("/push/devices", json=body("https://Web.Push.Apple.com/AbC"))
    assert [d["endpoint"] for d in rows(push_app)] == ["https://web.push.apple.com/AbC"]


def test_all_five_kinds_are_accepted(push_app, make_client):
    c = make_client()
    for kind in ("new_task", "to_review", "reviewed", "comment", "deadline"):
        assert c.put("/push/prefs", json={"kind": kind, "enabled": True}).status_code == 200


@pytest.mark.parametrize("path,method", [("/push/devices", "post"), ("/push/prefs", "put")])
@pytest.mark.parametrize("content", [b"not json", b"[1]", b'"x"', b""])
def test_non_object_body_is_400(push_app, make_client, path, method, content):
    c = make_client()
    r = getattr(c, method)(path, content=content, headers={"content-type": "application/json"})
    assert r.status_code == 400


def test_password_change_failure_keeps_old_password_and_devices(push_app, make_client, monkeypatch):
    from app.core.db import DatabaseError

    c = make_client()
    c.post("/push/devices", json=body(GOOD))
    db = push_app.state.db
    real = db.batch

    def broken(statements):
        raise DatabaseError("boom")

    monkeypatch.setattr(db, "batch", broken)
    c.post("/me/password", data={"current_password": "password1", "new_password": "password22"})
    monkeypatch.setattr(db, "batch", real)
    assert len(rows(push_app)) == 1
    other = TestClient(push_app, raise_server_exceptions=False)
    r = other.post("/login", data={"name": "가온", "password": "password1"}, follow_redirects=False)
    assert r.status_code == 303


def test_pywebpush_sender_sends_ttl_and_urgency_headers():
    import base64
    import http.server
    import threading

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from py_vapid import Vapid

    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            seen.append({k.lower(): v for k, v in self.headers.items()})
            self.send_response(201)
            self.end_headers()

        def log_message(self, *args):
            pass

    def b64(raw):
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    vapid = Vapid()
    vapid.generate_keys()
    private = b64(
        vapid.private_key.private_numbers().private_value.to_bytes(32, "big"),
    )
    public = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        sub = Subscription(f"http://127.0.0.1:{server.server_port}/x", b64(public), b64(b"a" * 16))
        sender = senders.PywebpushSender(private, "mailto:a@example.com")
        assert sender.send(sub, "hi") == 201
        assert sender.send(sub, "hi", ttl=60) == 201
    finally:
        server.shutdown()
        server.server_close()
    assert [h["ttl"] for h in seen] == ["86400", "60"]
    assert all(h["urgency"] == "high" for h in seen)


def test_deliver_passes_ttl(push_app):
    fake = FakeSender()
    sent = []
    fake.send = lambda sub, payload, ttl=86400: sent.append(ttl) or 201
    device = {"id": 1, "endpoint": GOOD, "p256dh": "p", "auth": "a"}
    service.deliver(push_app.state.db, fake, [device], "x", ttl=60)
    service.deliver(push_app.state.db, fake, [device], "x")
    assert sent == [60, 86400]
