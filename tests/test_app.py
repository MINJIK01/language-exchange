import logging

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.deps import get_db
from app.main import create_app


def test_health_ok_and_migrations_ran(client, app):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    tables = app.state.db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").rows
    assert {"name": "schema_migrations"} in tables


def test_health_reports_unreachable_database(tmp_path, fixed_clock):
    s = Settings(str(tmp_path), None, "test-secret", "test-invite")  # 디렉터리라 열 수 없다
    r = TestClient(create_app(s, clock=fixed_clock), raise_server_exceptions=False).get("/health")
    assert r.status_code == 503 and r.json() == {"status": "error"}


def test_health_logs_why_it_failed(tmp_path, fixed_clock, caplog):
    s = Settings(str(tmp_path), None, "test-secret", "test-invite")
    with caplog.at_level(logging.WARNING, logger="app.core.health"):
        TestClient(create_app(s, clock=fixed_clock), raise_server_exceptions=False).get("/health")
    assert any("health check failed" in r.getMessage() for r in caplog.records)


def test_migrations_run_once_across_requests(settings, fixed_clock, tmp_path):
    mig = tmp_path / "migrations"
    mig.mkdir()
    (mig / "0001_a.sql").write_text("CREATE TABLE a (id INTEGER PRIMARY KEY);")
    app = create_app(settings, clock=fixed_clock, migrations_dir=mig)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/health").status_code == 200
    assert client.get("/health").status_code == 200
    rows = app.state.db.execute("SELECT name FROM schema_migrations").rows
    assert rows == [{"name": "0001_a.sql"}]


def test_failed_migration_returns_503_and_is_retried(settings, fixed_clock, tmp_path):
    mig = tmp_path / "migrations"
    mig.mkdir()
    bad = mig / "0001_bad.sql"
    bad.write_text("CREATE TABLE broken (;")
    app = create_app(settings, clock=fixed_clock, migrations_dir=mig)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/health").status_code == 503
    bad.write_text("CREATE TABLE fixed (id INTEGER PRIMARY KEY);")
    assert client.get("/health").status_code == 200
    rows = app.state.db.execute("SELECT name FROM schema_migrations").rows
    assert rows == [{"name": "0001_bad.sql"}]


def test_db_fixture_is_migrated_and_not_migrated_again(db, app):
    assert db is app.state.db and app.state.migrated is True
    assert db.execute("SELECT count(*) AS c FROM schema_migrations").rows == [{"c": 10}]
    assert get_db(Request({"type": "http", "app": app})) is db


def test_health_returns_503_for_duplicate_migration_numbers(settings, fixed_clock, tmp_path):
    mig = tmp_path / "migrations"
    mig.mkdir()
    (mig / "0001_a.sql").write_text("CREATE TABLE a (id INTEGER PRIMARY KEY);")
    (mig / "0001_b.sql").write_text("CREATE TABLE b (id INTEGER PRIMARY KEY);")
    app = create_app(settings, clock=fixed_clock, migrations_dir=mig)
    r = TestClient(app, raise_server_exceptions=False).get("/health")
    assert r.status_code == 503 and r.json() == {"status": "error"}


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_public_api_docs_are_disabled(client, path):
    assert client.get(path).status_code == 404


def test_not_found_page_in_korean_by_default(client):
    r = client.get("/nope")
    assert r.status_code == 404 and "페이지를 찾을 수 없어요" in r.text and 'lang="ko"' in r.text


def test_not_found_page_in_chinese(client):
    r = client.get("/nope", headers={"Accept-Language": "zh-CN,zh;q=0.9"})
    assert r.status_code == 404 and "找不到这个页面" in r.text and 'lang="zh-Hans"' in r.text


def test_server_error_page_hides_details(app, client):
    def boom():
        raise RuntimeError("secret detail")

    app.add_api_route("/boom", boom)
    r = client.get("/boom")
    assert r.status_code == 500 and "문제가 생겼어요" in r.text and "secret detail" not in r.text


def test_static_files_are_served(client):
    assert client.get("/static/style.css").status_code == 200


def test_app_uses_injected_clock(app, fixed_clock):
    assert app.state.clock is fixed_clock
