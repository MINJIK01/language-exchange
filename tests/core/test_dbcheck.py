import httpx

from app.core.dbcheck import main
from tests.fakes.fake_turso import fake_turso_transport


def test_dbcheck_ok_with_sqlite(tmp_path, capsys):
    env = {"SESSION_SECRET": "s", "INVITE_CODE": "i", "TURSO_DATABASE_URL": str(tmp_path / "a.db")}
    assert main(env) == 0 and capsys.readouterr().out.startswith("ok:")


def test_dbcheck_fails_on_bad_database(tmp_path, capsys):
    env = {"SESSION_SECRET": "s", "INVITE_CODE": "i", "TURSO_DATABASE_URL": str(tmp_path)}
    assert main(env) == 1 and capsys.readouterr().out.startswith("error:")


def test_dbcheck_reports_config_error(capsys):
    assert main({}) == 1 and "SESSION_SECRET" in capsys.readouterr().out


def test_dbcheck_round_trips_values_against_fake_turso(tmp_path, capsys):
    env = {
        "SESSION_SECRET": "s",
        "INVITE_CODE": "i",
        "TURSO_DATABASE_URL": "libsql://fake.turso.io",
        "TURSO_AUTH_TOKEN": "test-token",
    }
    client = httpx.Client(transport=fake_turso_transport(tmp_path / "fake.db"))
    assert main(env, client=client) == 0
    out = capsys.readouterr().out
    assert out.startswith("ok: fake.turso.io, applied:")
    assert "libsql://" not in out and "test-token" not in out


def test_dbcheck_fails_on_value_round_trip_mismatch(tmp_path, capsys, monkeypatch):
    from app.core import dbcheck
    from app.core.db import Result, SqliteDatabase

    class Lossy(SqliteDatabase):
        def batch(self, statements):
            real = super().batch(statements)
            if statements[0][0].startswith("SELECT ? AS i"):
                return [
                    Result(
                        rows=[{**real[0].rows[0], "i": 2**53}], rows_affected=0, last_insert_id=None
                    )
                ]
            return real

    monkeypatch.setattr(
        dbcheck, "open_database", lambda settings, client=None: Lossy(tmp_path / "l.db")
    )
    env = {"SESSION_SECRET": "s", "INVITE_CODE": "i", "TURSO_DATABASE_URL": str(tmp_path / "l.db")}
    assert main(env) == 1
    assert capsys.readouterr().out.startswith("error: value round trip mismatch:")
