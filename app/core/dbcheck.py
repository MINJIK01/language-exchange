"""Check the database connection and apply migrations: ``python -m app.core.dbcheck``."""

import os
import sys
from collections.abc import Mapping
from urllib.parse import urlsplit

import httpx

from app.core.clock import SystemClock
from app.core.config import ConfigError, is_turso_url, load_settings
from app.core.db import DatabaseError, open_database
from app.core.migrate import MIGRATIONS_DIR, apply_migrations

_PROBE_PARAMS = (2**53 + 1, 1.5, "가 你", b"\x00\x01", None)
_PROBE_EXPECTED = {"i": 2**53 + 1, "f": 1.5, "t": "가 你", "b": b"\x00\x01", "n": None}


def main(environ: Mapping[str, str], *, client: httpx.Client | None = None) -> int:
    try:
        settings = load_settings(environ)
        db = open_database(settings, client=client)
        applied = apply_migrations(db, MIGRATIONS_DIR, SystemClock())
        db.execute("SELECT 1")
        # Exercise batch and every value type on the target database.
        results = db.batch([("SELECT ? AS i, ? AS f, ? AS t, ? AS b, ? AS n", _PROBE_PARAMS)])
        rows = results[0].rows
        if rows != [_PROBE_EXPECTED]:
            print(f"error: value round trip mismatch: {rows}")
            return 1
    except (ConfigError, DatabaseError, ValueError) as exc:
        print(f"error: {exc}")
        return 1
    url = settings.database_url
    target = (urlsplit(url).hostname or url) if is_turso_url(url) else url
    print(f"ok: {target}, applied: {applied}")
    return 0


if __name__ == "__main__":
    sys.exit(main(os.environ))
