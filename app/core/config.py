from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_DATABASE_URL = "local.db"


class ConfigError(Exception):
    """Raised when the environment is missing or has inconsistent settings."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    turso_auth_token: str | None = field(repr=False)
    session_secret: str = field(repr=False)
    invite_code: str


def is_turso_url(url: str) -> bool:
    return url.startswith(("libsql://", "https://"))


def _get(environ: Mapping[str, str], name: str) -> str | None:
    # An empty string counts as unset.
    return environ.get(name) or None


def _require(environ: Mapping[str, str], name: str) -> str:
    value = _get(environ, name)
    if value is None:
        raise ConfigError(f"Missing required environment variable: {name}")
    return value


def load_settings(environ: Mapping[str, str]) -> Settings:
    session_secret = _require(environ, "SESSION_SECRET")
    invite_code = _require(environ, "INVITE_CODE")
    database_url = _get(environ, "TURSO_DATABASE_URL") or DEFAULT_DATABASE_URL
    turso_auth_token = _get(environ, "TURSO_AUTH_TOKEN")
    if is_turso_url(database_url) and turso_auth_token is None:
        raise ConfigError("TURSO_AUTH_TOKEN is required when TURSO_DATABASE_URL points at Turso")
    return Settings(
        database_url=database_url,
        turso_auth_token=turso_auth_token,
        session_secret=session_secret,
        invite_code=invite_code,
    )
