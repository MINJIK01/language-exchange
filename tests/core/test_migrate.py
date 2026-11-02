from datetime import UTC, datetime

import pytest

from app.core.clock import FixedClock
from app.core.db import DatabaseError, SqliteDatabase
from app.core.migrate import apply_migrations, split_statements

CLOCK = FixedClock(datetime(2026, 11, 2, 15, 0, tzinfo=UTC))


def write(d, name, sql):
    (d / name).write_text(sql, encoding="utf-8")


def test_split_statements_drops_comments_and_blank_parts():
    sql = "-- 사용자\nCREATE TABLE a (id INTEGER);\n\nCREATE TABLE b (id INTEGER)\n"
    assert split_statements(sql) == ["CREATE TABLE a (id INTEGER)", "CREATE TABLE b (id INTEGER)"]


def test_split_statements_of_comment_only_file_is_empty():
    assert split_statements("-- nothing\n\n") == []


def test_applies_in_order_once(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    write(d, "0002_b.sql", "CREATE TABLE b (a_id INTEGER REFERENCES a(id));")
    write(d, "0001_a.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
    (d / ".gitkeep").write_text("")
    db = SqliteDatabase(tmp_path / "t.db")
    assert apply_migrations(db, d, CLOCK) == ["0001_a.sql", "0002_b.sql"]
    assert apply_migrations(db, d, CLOCK) == []
    assert db.execute("SELECT name, applied_at FROM schema_migrations ORDER BY name").rows == [
        {"name": "0001_a.sql", "applied_at": "2026-11-02T15:00:00+00:00"},
        {"name": "0002_b.sql", "applied_at": "2026-11-02T15:00:00+00:00"},
    ]


def test_failed_migration_leaves_nothing_behind(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    write(d, "0001_bad.sql", "CREATE TABLE ok (id INTEGER);\nCREATE TABLE broken (;")
    db = SqliteDatabase(tmp_path / "t.db")
    with pytest.raises(DatabaseError):
        apply_migrations(db, d, CLOCK)
    tables = db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").rows
    assert {"name": "ok"} not in tables
    assert db.execute("SELECT count(*) AS c FROM schema_migrations").rows == [{"c": 0}]


def test_concurrent_apply_is_tolerated(tmp_path):
    # 첫 batch 직전에 "다른 인스턴스"가 같은 마이그레이션을 먼저 적용한 상황
    d = tmp_path / "m"
    d.mkdir()
    write(d, "0001_a.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
    real = SqliteDatabase(tmp_path / "t.db")

    class Racing:
        raced = False

        def execute(self, sql, params=()):
            return real.execute(sql, params)

        def batch(self, statements):
            if not self.raced:
                self.raced = True
                real.batch(statements)  # 다른 인스턴스가 먼저 끝냄
            return real.batch(statements)

    assert apply_migrations(Racing(), d, CLOCK) == []
    assert real.execute("SELECT count(*) AS c FROM schema_migrations").rows == [{"c": 1}]


def test_rejects_badly_named_file(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    write(d, "add_users.sql", "SELECT 1;")
    with pytest.raises(ValueError, match="add_users.sql"):
        apply_migrations(SqliteDatabase(tmp_path / "t.db"), d, CLOCK)


def test_rejects_duplicate_numbers(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    write(d, "0001_a.sql", "CREATE TABLE a (id INTEGER);")
    write(d, "0001_b.sql", "CREATE TABLE b (id INTEGER);")
    db = SqliteDatabase(tmp_path / "t.db")
    with pytest.raises(ValueError) as excinfo:
        apply_migrations(db, d, CLOCK)
    assert "0001_a.sql" in str(excinfo.value)
    assert "0001_b.sql" in str(excinfo.value)
    assert db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").rows == []


def test_rejects_missing_directory(tmp_path):
    db = SqliteDatabase(tmp_path / "t.db")
    with pytest.raises(ValueError, match="nope"):
        apply_migrations(db, tmp_path / "nope", CLOCK)


@pytest.mark.parametrize(
    "sql",
    [
        "PRAGMA foreign_keys = OFF;",
        "pragma  Foreign_Keys=off;",
        "CREATE TABLE a (id INTEGER);\nDROP TABLE a;",
        "drop table a;",
    ],
)
def test_rejects_table_rebuild_statements(tmp_path, sql):
    d = tmp_path / "m"
    d.mkdir()
    write(d, "0001_rebuild.sql", sql)
    db = SqliteDatabase(tmp_path / "t.db")
    with pytest.raises(ValueError, match="0001_rebuild.sql"):
        apply_migrations(db, d, CLOCK)
    assert db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").rows == []


def test_forbidden_words_in_comments_are_allowed(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    write(
        d,
        "0001_a.sql",
        "-- DROP TABLE and PRAGMA foreign_keys are not used\nCREATE TABLE a (id INTEGER);",
    )
    assert apply_migrations(SqliteDatabase(tmp_path / "t.db"), d, CLOCK) == ["0001_a.sql"]
