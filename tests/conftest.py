from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.core.clock import FixedClock
from app.core.config import Settings
from app.core.migrate import apply_migrations
from app.main import create_app


@pytest.fixture
def fixed_clock():
    return FixedClock(datetime(2026, 11, 2, 15, 0, tzinfo=UTC))


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=str(tmp_path / "test.db"),
        turso_auth_token=None,
        session_secret="test-secret",
        invite_code="test-invite",
    )


@pytest.fixture
def app(settings, fixed_clock):
    return create_app(settings, clock=fixed_clock)


@pytest.fixture
def client(app):
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def db(app, fixed_clock):
    """The app's database with migrations applied, for service tests."""
    apply_migrations(app.state.db, app.state.migrations_dir, fixed_clock)
    app.state.migrated = True
    return app.state.db


@pytest.fixture
def login_as(app, db, fixed_clock):
    """Factory: create a user and return a separate TestClient logged in as that user."""
    from app.auth import service

    def make(name="가온", password="password1", **user_fields):
        service.create_user(db, fixed_clock, name, password, **user_fields)
        c = TestClient(app, raise_server_exceptions=False)
        c.post("/login", data={"name": name, "password": password})
        return c

    return make
