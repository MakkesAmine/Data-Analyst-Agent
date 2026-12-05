"""Database settings, read from the project's .env file (environment variables win)."""

from __future__ import annotations

from pathlib import Path

from psycopg.conninfo import make_conninfo
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
READONLY_ROLE = "analyst_ro"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    pg_host: str = "127.0.0.1"  # not "localhost": Windows tries IPv6 first and waits
    pg_port: int = 5433
    pg_admin_user: str = "postgres"
    pg_admin_password: SecretStr = SecretStr("")
    analyst_ro_password: SecretStr = SecretStr("")


def _dsn(user: str, password: SecretStr, dbname: str, settings: Settings | None) -> str:
    settings = settings or Settings()
    # make_conninfo quotes every value, so any character in a password is safe.
    return make_conninfo(
        host=settings.pg_host,
        port=settings.pg_port,
        user=user,
        password=password.get_secret_value(),
        dbname=dbname,
    )


def admin_dsn(dbname: str, settings: Settings | None = None) -> str:
    """Connection string for the admin role. Loaders only: the agent never uses it."""
    settings = settings or Settings()
    return _dsn(settings.pg_admin_user, settings.pg_admin_password, dbname, settings)


def readonly_dsn(dbname: str, settings: Settings | None = None) -> str:
    """Connection string for analyst_ro, the role the MCP server uses."""
    settings = settings or Settings()
    return _dsn(READONLY_ROLE, settings.analyst_ro_password, dbname, settings)
