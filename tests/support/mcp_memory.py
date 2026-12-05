"""The real MCP server, connected in memory to the agent's client: no process, no network."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langchain_mcp_adapters.tools import load_mcp_tools
from mcp.shared.memory import create_connected_server_and_client_session
from psycopg_pool import ConnectionPool

from agent_api.database import Database
from mcp_server.server import build_server


@asynccontextmanager
async def in_memory_database(pool: ConnectionPool) -> AsyncIterator[Database]:
    """Opened inside each test, not in a fixture: pytest-asyncio would close a fixture in
    another task than the one that opened it, which the MCP client does not allow."""
    async with create_connected_server_and_client_session(build_server(pool)) as session:
        yield Database(await load_mcp_tools(session))
