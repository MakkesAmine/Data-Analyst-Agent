"""API settings, read from the project's .env file (environment variables win)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from agent_api.state import Mode
from mcp_server.config import PROJECT_ROOT


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    agent_database: str = "olist"
    agent_mode: Mode = "full"
    agent_explore: bool = True
    # Empty: the API starts the MCP server itself (stdio). An address (http://mcp:8765/mcp in
    # docker compose): the API reaches a server that runs on its own, over HTTP.
    agent_mcp_url: str = ""
    # The addresses the web interface is served from, comma-separated in .env.
    web_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]
    # Where conversations are kept between two requests. Empty: in memory, lost when the API
    # stops. A PostgreSQL DSN keeps them across restarts (psycopg's async mode needs a selector
    # event loop: the default on Linux, not on Windows).
    checkpoint_dsn: SecretStr = SecretStr("")
    # The public demo: a few free questions per visitor (browser) and per day, and a cap.
    demo_limits: bool = False
    demo_per_visitor: int = 3
    demo_daily_cap: int = 60
    # What describes the data for the interface (dataset.py), and the answers computed in advance
    # from the examples it lists (uv run python -m agent_api.examples).
    dataset_file: Path = Path(__file__).with_name("dataset.json")
    examples_file: Path = Path(__file__).with_name("examples.json")

    @field_validator("web_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value
