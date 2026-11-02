import json

import httpx
import pytest

from app.core.config import Settings
from app.core.db import (
    DatabaseError,
    SqliteDatabase,
    TursoHttpDatabase,
    open_database,
)
from tests.fakes.fake_turso import fake_turso_transport


@pytest.fixture(params=["sqlite", "turso"])
def db(request, tmp_path):
    path = tmp_path / "t.db"
    if request.param == "sqlite":
        return SqliteDatabase(path)
    client = httpx.Client(transport=fake_turso_transport(path))
    return TursoHttpDatabase("libsql://fake.turso.io", "test-token", client=client)


def test_values_round_trip(db):
    db.execute(
        "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, score REAL, data BLOB, note TEXT)"
    )
    db.execute("INSERT INTO t VALUES (?, ?, ?, ?, ?)", (1, "가나 你好", 1.5, b"\x00\x01", None))
    assert db.execute("SELECT * FROM t").rows == [
        {"id": 1, "name": "가나 你好", "score": 1.5, "data": b"\x00\x01", "note": None}
    ]


def test_large_integer_round_trips(db):
    assert db.execute("SELECT ? AS n", (2**53 + 1,)).rows == [{"n": 2**53 + 1}]


def test_insert_reports_last_insert_id_and_rows_affected(db):
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")
    r = db.execute("INSERT INTO t (name) VALUES (?)", ("a",))
    assert r.last_insert_id == 1 and r.rows_affected == 1


def test_update_reports_no_last_insert_id(db):
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")
    db.execute("INSERT INTO t (name) VALUES (?)", ("a",))
    r = db.execute("UPDATE t SET name = ?", ("b",))
    assert r.rows_affected == 1 and r.last_insert_id is None
    batch = db.batch([("INSERT INTO t (name) VALUES (?)", ("c",)), ("UPDATE t SET name = 'd'", ())])
    assert batch[0].last_insert_id == 2 and batch[1].last_insert_id is None


def test_batch_returns_one_result_per_statement(db):
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    results = db.batch([("INSERT INTO t VALUES (?)", (1,)), ("SELECT count(*) AS c FROM t", ())])
    assert len(results) == 2 and results[1].rows == [{"c": 1}]


def test_batch_is_atomic(db):
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    with pytest.raises(DatabaseError):
        db.batch([("INSERT INTO t VALUES (?)", (1,)), ("INSERT INTO t VALUES (?)", (1,))])
    assert db.execute("SELECT count(*) AS c FROM t").rows == [{"c": 0}]


def test_sql_error_raises_database_error(db):
    with pytest.raises(DatabaseError):
        db.execute("SELECT * FROM no_such_table")


def test_foreign_keys_are_enforced(db):
    db.execute("CREATE TABLE p (id INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE c (id INTEGER PRIMARY KEY, p_id INTEGER NOT NULL REFERENCES p(id))")
    with pytest.raises(DatabaseError):
        db.execute("INSERT INTO c (p_id) VALUES (?)", (99,))


def _recording_database(tmp_path):
    """A Turso client backed by the fake, plus the list of JSON bodies it was sent."""
    inner = fake_turso_transport(tmp_path / "t.db", token="tok")
    requests: list[httpx.Request] = []
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        bodies.append(json.loads(request.content))
        return inner.handle_request(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return TursoHttpDatabase("libsql://x.turso.io", "tok", client=client), requests, bodies


def test_turso_posts_to_v2_pipeline_with_bearer_token(tmp_path):
    database, requests, bodies = _recording_database(tmp_path)
    database.execute("SELECT 1 AS one")
    assert len(requests) == 1
    assert str(requests[0].url) == "https://x.turso.io/v2/pipeline"
    assert requests[0].method == "POST"
    assert requests[0].headers["authorization"] == "Bearer tok"
    assert bodies[0]["requests"][-1] == {"type": "close"}


def test_turso_encodes_each_value_type(tmp_path):
    database, _, bodies = _recording_database(tmp_path)
    database.execute("SELECT ?, ?, ?, ?, ?, ?", (None, True, 7, 1.5, "가", b"\x00\x01"))
    assert bodies[0]["requests"][1]["stmt"]["args"] == [
        {"type": "null"},
        {"type": "integer", "value": "1"},
        {"type": "integer", "value": "7"},
        {"type": "float", "value": 1.5},
        {"type": "text", "value": "가"},
        {"type": "blob", "base64": "AAE="},
    ]


def test_turso_batch_uses_conditional_transaction(tmp_path):
    database, _, bodies = _recording_database(tmp_path)
    database.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    database.batch([("INSERT INTO t VALUES (?)", (1,)), ("SELECT * FROM t", ())])
    batch_requests = [r for r in bodies[-1]["requests"] if r["type"] == "batch"]
    assert len(batch_requests) == 1
    steps = batch_requests[0]["batch"]["steps"]
    assert [s["stmt"]["sql"] for s in steps] == [
        "BEGIN",
        "INSERT INTO t VALUES (?)",
        "SELECT * FROM t",
        "COMMIT",
        "ROLLBACK",
    ]
    assert [s["condition"] for s in steps] == [
        None,
        {"type": "ok", "step": 0},
        {"type": "ok", "step": 1},
        {"type": "ok", "step": 2},
        {"type": "not", "cond": {"type": "ok", "step": 3}},
    ]


def test_turso_http_error_raises_without_leaking_token():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="unauthorized")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    database = TursoHttpDatabase("libsql://x.turso.io", "tok", client=client)
    with pytest.raises(DatabaseError) as excinfo:
        database.execute("SELECT 1")
    assert "401" in str(excinfo.value)
    assert "tok" not in str(excinfo.value)


def test_open_database_picks_implementation(tmp_path):
    base = dict(session_secret="s", invite_code="i")
    assert isinstance(open_database(Settings(str(tmp_path / "a.db"), None, **base)), SqliteDatabase)
    assert isinstance(
        open_database(Settings("libsql://x.turso.io", "tok", **base)), TursoHttpDatabase
    )
