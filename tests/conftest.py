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
