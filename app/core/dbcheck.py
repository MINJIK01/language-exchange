"""Check the database connection and apply migrations: ``python -m app.core.dbcheck``."""

import os
import sys
from collections.abc import Mapping
from urllib.parse import urlsplit

from app.core.clock import SystemClock
from app.core.config import ConfigError, is_turso_url, load_settings
from app.core.db import DatabaseError, open_database
from app.core.migrate import MIGRATIONS_DIR, apply_migrations


def main(environ: Mapping[str, str]) -> int:
    try:
        settings = load_settings(environ)
        db = open_database(settings)
        applied = apply_migrations(db, MIGRATIONS_DIR, SystemClock())
        db.execute("SELECT 1")
    except (ConfigError, DatabaseError, ValueError) as exc:
        print(f"error: {exc}")
        return 1
    url = settings.database_url
    target = (urlsplit(url).hostname or url) if is_turso_url(url) else url
    print(f"ok: {target}, applied: {applied}")
    return 0


if __name__ == "__main__":
    sys.exit(main(os.environ))
