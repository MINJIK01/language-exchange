from app.core.dbcheck import main


def test_dbcheck_ok_with_sqlite(tmp_path, capsys):
    env = {"SESSION_SECRET": "s", "INVITE_CODE": "i", "TURSO_DATABASE_URL": str(tmp_path / "a.db")}
    assert main(env) == 0 and capsys.readouterr().out.startswith("ok:")


def test_dbcheck_fails_on_bad_database(tmp_path, capsys):
    env = {"SESSION_SECRET": "s", "INVITE_CODE": "i", "TURSO_DATABASE_URL": str(tmp_path)}
    assert main(env) == 1 and capsys.readouterr().out.startswith("error:")


def test_dbcheck_reports_config_error(capsys):
    assert main({}) == 1 and "SESSION_SECRET" in capsys.readouterr().out
