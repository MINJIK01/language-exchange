import base64
from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_DATABASE_URL = "local.db"
SITE_URL = "https://language-exchange-eight.vercel.app"
VAPID_SUBJECT = SITE_URL


class ConfigError(Exception):
    """Raised when the environment is missing or has inconsistent settings."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    turso_auth_token: str | None = field(repr=False)
    session_secret: str = field(repr=False)
    invite_code: str
    vapid_private_key: str | None = field(default=None, repr=False)
    cron_secret: str | None = field(default=None, repr=False)


def is_turso_url(url: str) -> bool:
    return url.startswith(("libsql://", "https://"))


def vapid_public_key(private_key: str) -> str:
    """Base64url of the uncompressed P-256 public point for a base64url raw private key."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    raw = base64.urlsafe_b64decode(private_key + "=" * (-len(private_key) % 4))
    key = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
    point = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(point).rstrip(b"=").decode()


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
        vapid_private_key=_get(environ, "VAPID_PRIVATE_KEY"),
        cron_secret=_get(environ, "CRON_SECRET"),
    )
