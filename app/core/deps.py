import threading

from fastapi import Request

from app.core.clock import Clock
from app.core.config import Settings
from app.core.db import Database
from app.core.migrate import apply_migrations

_migrate_lock = threading.Lock()


def get_db(request: Request) -> Database:
    """Return the app's database, applying migrations once per app before the first use."""
    state = request.app.state
    if not getattr(state, "migrated", False):
        with _migrate_lock:
            if not getattr(state, "migrated", False):
                apply_migrations(state.db, state.migrations_dir, state.clock)
                # Set only after success so a failure is retried on the next request.
                state.migrated = True
    return state.db


def get_clock(request: Request) -> Clock:
    return request.app.state.clock


def get_settings(request: Request) -> Settings:
    return request.app.state.settings
