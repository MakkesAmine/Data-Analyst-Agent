"""Shared fixtures."""

import psycopg
import pytest

from loaders.settings import admin_dsn


@pytest.fixture(scope="session")
def require_db():
    """Skip the test when the PostgreSQL container is not running."""
    try:
        with psycopg.connect(admin_dsn("postgres"), connect_timeout=3):
            pass
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL is not reachable: start it with `docker compose up -d db`")
