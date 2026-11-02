import pytest

from app.core.config import ConfigError, is_turso_url, load_settings

BASE = {"SESSION_SECRET": "s", "INVITE_CODE": "i"}


def test_defaults_to_local_sqlite_file():
    s = load_settings(BASE)
    assert s.database_url == "local.db" and s.turso_auth_token is None


def test_reads_turso_settings():
    s = load_settings(
        {**BASE, "TURSO_DATABASE_URL": "libsql://x.turso.io", "TURSO_AUTH_TOKEN": "tok"}
    )
    assert s.database_url == "libsql://x.turso.io" and s.turso_auth_token == "tok"


@pytest.mark.parametrize("missing", ["SESSION_SECRET", "INVITE_CODE"])
def test_missing_required_variable_names_it(missing):
    env = {k: v for k, v in BASE.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        load_settings(env)


def test_turso_url_without_token_is_an_error():
    with pytest.raises(ConfigError, match="TURSO_AUTH_TOKEN"):
        load_settings({**BASE, "TURSO_DATABASE_URL": "libsql://x.turso.io"})


def test_is_turso_url():
    assert is_turso_url("libsql://x.turso.io") and is_turso_url("https://x.turso.io")
    assert not is_turso_url("local.db") and not is_turso_url("/tmp/a.db")


def test_empty_required_variable_counts_as_missing():
    with pytest.raises(ConfigError, match="SESSION_SECRET"):
        load_settings({"SESSION_SECRET": "", "INVITE_CODE": "i"})


def test_empty_database_url_falls_back_to_local_file():
    s = load_settings({**BASE, "TURSO_DATABASE_URL": ""})
    assert s.database_url == "local.db"


def test_repr_does_not_leak_secrets():
    s = load_settings(
        {
            **BASE,
            "SESSION_SECRET": "very-secret-session",
            "TURSO_DATABASE_URL": "libsql://x.turso.io",
            "TURSO_AUTH_TOKEN": "very-secret-token",
        }
    )
    assert "very-secret-session" not in repr(s)
    assert "very-secret-token" not in repr(s)
