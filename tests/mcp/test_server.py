"""Tests for the MCP server.

Most tests talk to the server through a real MCP client connected in memory (no network), on
the synthetic mini Olist (mcp_test). The last one starts the real command over stdio.
"""

import json
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session

import mcp_server.__main__ as entry
from mcp_server.db import run_readonly
from mcp_server.server import build_server

EXPECTED_TOOLS = {"list_tables", "describe_table", "sample_values", "run_readonly_query"}


def text_of(result) -> str:
    return " ".join(block.text for block in result.content if block.type == "text")


def connect(pool):
    """An MCP client connected in memory to the server.

    Opened inside each test, not in a fixture: pytest-asyncio would close a fixture in another
    task than the one that opened it, which the MCP client's task group does not allow.
    """
    return create_connected_server_and_client_session(build_server(pool))


@pytest.mark.db
async def test_lists_the_four_tools(ro_pool):
    async with connect(ro_pool) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == EXPECTED_TOOLS
        assert all(tool.description for tool in tools)
        assert all(tool.annotations and tool.annotations.readOnlyHint for tool in tools)


@pytest.mark.db
async def test_query_tool_returns_structured_rows(ro_pool):
    async with connect(ro_pool) as client:
        result = await client.call_tool(
            "run_readonly_query", {"sql": "SELECT count(*) AS n FROM orders"}
        )
        assert result.isError is False
        assert result.structuredContent["columns"] == ["n"]
        assert result.structuredContent["rows"] == [[3]]
        two = await client.call_tool(
            "run_readonly_query", {"sql": "SELECT order_id FROM orders", "max_rows": 2}
        )
        assert two.structuredContent["row_count"] == 2
        assert two.structuredContent["truncated"] is True


@pytest.mark.db
async def test_query_tool_refuses_writes(ro_pool):
    async with connect(ro_pool) as client:
        result = await client.call_tool("run_readonly_query", {"sql": "DELETE FROM orders"})
        assert result.isError is True
        assert "refused: write operations are not allowed" in text_of(result)
        assert run_readonly(ro_pool, "SELECT count(*) FROM orders").rows == [[3]]


@pytest.mark.db
async def test_query_tool_reports_sql_errors(ro_pool):
    async with connect(ro_pool) as client:
        result = await client.call_tool("run_readonly_query", {"sql": "SELECT nope FROM orders"})
        assert result.isError is True
        assert "query failed:" in text_of(result)
        assert "nope" in text_of(result)


@pytest.mark.db
async def test_describe_tool_unknown_table(ro_pool):
    async with connect(ro_pool) as client:
        result = await client.call_tool("describe_table", {"table": "order"})
        assert result.isError is True
        assert "unknown table 'order'" in text_of(result)
        assert "orders" in text_of(result)


@pytest.mark.db
async def test_catalog_tools_return_structured_content(ro_pool):
    async with connect(ro_pool) as client:
        tables = await client.call_tool("list_tables", {})
        assert "orders" in {table["name"] for table in tables.structuredContent["tables"]}
        orders = await client.call_tool("describe_table", {"table": "orders"})
        assert orders.structuredContent["name"] == "orders"
        values = await client.call_tool(
            "sample_values", {"table": "order_items", "column": "seller_id", "limit": 1}
        )
        assert values.structuredContent["values"] == [{"value": "s2", "count": 2}]


@pytest.mark.db
async def test_text_content_is_compact_json(ro_pool):
    """The text is what most clients show the model: the same JSON, without indentation."""
    async with connect(ro_pool) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        calls = {
            "list_tables": {},
            "describe_table": {"table": "orders"},
            "sample_values": {"table": "customers", "column": "customer_city"},
            "run_readonly_query": {"sql": "SELECT customer_city FROM customers"},
        }
        for name, arguments in calls.items():
            result = await client.call_tool(name, arguments)
            text = text_of(result)
            assert "\n" not in text, name
            assert json.loads(text) == result.structuredContent, name
            assert tools[name].outputSchema is not None, name
        # Accents are kept as they are, not escaped as ã.
        assert "são paulo" in text_of(
            await client.call_tool("run_readonly_query", {"sql": "SELECT 'são paulo'"})
        )


def test_command_defaults():
    args = entry.parse_args([])
    assert args.transport == "stdio"
    assert args.database is None  # the database comes from the settings: olist by default


def test_command_exits_clearly_when_postgres_is_down(monkeypatch):
    monkeypatch.setenv("PG_PORT", "1")
    monkeypatch.setenv("ANALYST_RO_PASSWORD", "unused")
    monkeypatch.setattr(entry, "STARTUP_TIMEOUT_S", 1)
    with pytest.raises(SystemExit, match="PostgreSQL is not reachable at 127.0.0.1:1"):
        entry.main([])


def server_env(**extra: str) -> dict[str, str]:
    """What a client gives the server: the database settings, from the environment when there
    is no .env file (CI), plus the given ones."""
    names = ("PG_HOST", "PG_PORT", "ANALYST_RO_PASSWORD", "PGSSLMODE")
    return {name: os.environ[name] for name in names if name in os.environ} | extra


@pytest.mark.db
async def test_stdio_command_end_to_end(mcp_db):
    """The real command, as an MCP client starts it: nothing but the protocol on stdout."""
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_server"], env=server_env(MCP_DATABASE=mcp_db)
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        # sqlglot logs a warning for CALL: it must go to stderr, not into the protocol.
        refused = await session.call_tool("run_readonly_query", {"sql": "CALL p()"})
        assert refused.isError is True
        assert "refused:" in text_of(refused)
        result = await session.call_tool(
            "run_readonly_query", {"sql": "SELECT count(*) AS n FROM orders"}
        )
        assert result.structuredContent["rows"] == [[3]]


@pytest.mark.db
@pytest.mark.parametrize(("level", "logged"), [("INFO", True), ("WARNING", False)])
async def test_stdio_log_level(mcp_db, tmp_path, level, logged):
    """MCP_LOG_LEVEL decides whether the server writes a line for each request."""
    env = server_env(MCP_DATABASE=mcp_db, MCP_LOG_LEVEL=level)
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server"], env=env)
    with (tmp_path / "stderr.txt").open("w", encoding="utf-8") as errlog:
        async with (
            stdio_client(params, errlog=errlog) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            await session.list_tools()
    written = (tmp_path / "stderr.txt").read_text(encoding="utf-8")
    assert ("Processing request" in written) is logged
