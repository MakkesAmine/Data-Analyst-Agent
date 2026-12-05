"""MCP server settings, read from the project's .env file (environment variables win).

The server only knows the read-only role: there is no field for the admin password, so it
cannot connect with more rights than analyst_ro has, whatever its code does.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from psycopg.conninfo import make_conninfo
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
READONLY_ROLE = "analyst_ro"

type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class ServerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    pg_host: str = "127.0.0.1"  # not "localhost": Windows tries IPv6 first and waits
    pg_port: int = 5433
    analyst_ro_password: SecretStr
    mcp_database: str = "olist"
    mcp_host: str = "127.0.0.1"  # never exposed beyond this machine
    mcp_port: int = 8765
    # WARNING keeps the terminal of a command-line client clean: INFO logs every request.
    mcp_log_level: LogLevel = "INFO"

    def conninfo(self) -> str:
        return make_conninfo(
            host=self.pg_host,
            port=self.pg_port,
            dbname=self.mcp_database,
            user=READONLY_ROLE,
            password=self.analyst_ro_password.get_secret_value(),
            connect_timeout=5,
            application_name="data-analyst-mcp",
        )
