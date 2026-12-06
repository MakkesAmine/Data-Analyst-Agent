"""The agent's access to the database: only through the MCP server, never directly.

The tools come from langchain-mcp-adapters. A tool error (a refused query, an SQL error) is a
result with ok=False, not an exception: the graph shows it to the model, which corrects its
query. Reading the catalog is different: if list_tables or describe_table fails, the agent
cannot go on, and DatabaseError is raised.
"""

from __future__ import annotations

import os
import re
import sys
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.sessions import (
    Connection,
    StdioConnection,
    StreamableHttpConnection,
    create_session,
)
from langchain_mcp_adapters.tools import load_mcp_tools
from pydantic import BaseModel

REQUIRED_TOOLS = ("list_tables", "describe_table", "sample_values", "run_readonly_query")
EXPLORE_TOOLS = ("describe_table", "sample_values")
DEFAULT_HTTP_URL = "http://127.0.0.1:8765/mcp"
DESCRIPTION_MAX_CHARS = 300

# The words PostgreSQL 17 reserves (pg_get_keywords(), categories R and T): a column named
# like one of them must be quoted, for example "cross" in BIRD.
RESERVED_WORDS = frozenset(
    """all analyse analyze and any array as asc asymmetric authorization binary both case cast
    check collate collation column concurrently constraint create cross current_catalog
    current_date current_role current_schema current_time current_timestamp current_user
    default deferrable desc distinct do else end except false fetch for foreign freeze from
    full grant group having ilike in initially inner intersect into is isnull join lateral
    leading left like limit localtime localtimestamp natural not notnull null offset on only
    or order outer overlaps placing primary references returning right select session_user
    similar some symmetric system_user table tablesample then to trailing true union unique
    user using variadic verbose when where window with""".split()
)
# Shorter names for long PostgreSQL types: fewer tokens, same meaning for the model.
_SHORT_TYPES = (
    ("timestamp without time zone", "timestamp"),
    ("timestamp with time zone", "timestamptz"),
    ("character varying", "varchar"),
)
_PLAIN_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
_ERROR_PREFIX = re.compile(r"^Error executing tool [^:]*: ")


class ToolResult(BaseModel):
    ok: bool
    text: str  # the error message when ok is False
    data: dict[str, Any] | None = None  # the tool's structured answer when ok is True


class DatabaseError(RuntimeError):
    """The catalog could not be read: the agent cannot answer."""


def _text_of(content: str | list[Any]) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(
        block["text"]
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    )


class Database:
    """The four tools of the MCP server, called by name."""

    def __init__(self, tools: Sequence[BaseTool]) -> None:
        by_name = {tool.name: tool for tool in tools}
        missing = [name for name in REQUIRED_TOOLS if name not in by_name]
        if missing:
            raise ValueError(f"the MCP server does not offer: {', '.join(missing)}")
        self._tools = by_name

    @property
    def explore_tools(self) -> list[BaseTool]:
        """The only tools the model may call itself, while exploring."""
        return [self._tools[name] for name in EXPLORE_TOOLS]

    async def call(self, name: str, args: Mapping[str, Any]) -> ToolResult:
        call = {"name": name, "args": dict(args), "id": uuid.uuid4().hex, "type": "tool_call"}
        message = await self._tools[name].ainvoke(call)
        text = _text_of(message.content)
        if message.status == "error":
            return ToolResult(ok=False, text=_ERROR_PREFIX.sub("", text, count=1))
        artifact = message.artifact or {}
        return ToolResult(ok=True, text=text, data=artifact.get("structured_content"))

    async def _catalog(self, name: str, args: Mapping[str, Any]) -> dict[str, Any]:
        result = await self.call(name, args)
        if not result.ok or result.data is None:
            raise DatabaseError(f"{name} failed: {result.text}")
        return result.data

    async def list_tables(self, scope: str | None = None) -> list[dict[str, Any]]:
        args = {} if scope is None else {"scope": scope}
        return (await self._catalog("list_tables", args))["tables"]

    async def describe(self, tables: Sequence[str]) -> list[dict[str, Any]]:
        return [await self._catalog("describe_table", {"table": table}) for table in tables]

    async def run_query(self, sql: str, max_rows: int = 1000) -> ToolResult:
        return await self.call("run_readonly_query", {"sql": sql, "max_rows": max_rows})


def quote_name(name: str) -> str:
    """The name as SQL must write it: in double quotes unless plain lowercase."""
    if _PLAIN_NAME.match(name) and name not in RESERVED_WORDS:
        return name
    return '"' + name.replace('"', '""') + '"'


def short_description(description: str | None) -> str:
    """A description on one line (" | " between its lines), cut to 300 characters."""
    if not description:
        return ""
    text = " | ".join(line.strip() for line in description.splitlines() if line.strip())
    if len(text) > DESCRIPTION_MAX_CHARS:
        text = text[: DESCRIPTION_MAX_CHARS - 1] + "…"
    return text


def _short_type(type_name: str) -> str:
    for long, short in _SHORT_TYPES:
        type_name = type_name.replace(long, short)
    return type_name


def _with_description(line: str, description: str | None) -> str:
    text = short_description(description)
    return f"{line}: {text}" if text else line


def schema_text(descriptions: Sequence[Mapping[str, Any]]) -> str:
    """The schema given to the model: a line per table, then a line per column.

    For example "- customer_id text, → customers.customer_id: Key to customers…".
    Names are written as SQL must write them, so the model can copy them.
    """
    blocks = []
    for table in descriptions:
        lines = [_with_description(f"Table {quote_name(table['name'])}", table.get("description"))]
        for column in table["columns"]:
            parts = [f"{quote_name(column['name'])} {_short_type(column['type'])}"]
            if column.get("primary_key"):
                parts.append("PK")
            if reference := column.get("references"):
                target_table, _, target_column = reference.partition(".")
                parts.append(f"→ {quote_name(target_table)}.{quote_name(target_column)}")
            lines.append(_with_description("- " + ", ".join(parts), column.get("description")))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


@asynccontextmanager
async def open_database(connection: Connection) -> AsyncIterator[Database]:
    """Connect to the MCP server; the connection stays open inside the with block."""
    async with create_session(connection) as session:
        await session.initialize()
        yield Database(await load_mcp_tools(session))


# The settings the MCP server reads from its environment. The MCP client gives a child process
# almost no environment, so these are passed on one by one: nothing else of this process's
# environment (the admin password, the model keys) reaches the server.
SERVER_ENV = ("PG_HOST", "PG_PORT", "ANALYST_RO_PASSWORD", "PGSSLMODE", "MCP_DATABASE")


def stdio_connection(database: str | None = None) -> StdioConnection:
    """Start the MCP server as a child process that talks over stdin and stdout.

    The server reads its settings from this process's environment (SERVER_ENV) and, for what is
    missing there, from the project's .env; database replaces MCP_DATABASE.
    """
    connection = StdioConnection(
        transport="stdio", command=sys.executable, args=["-m", "mcp_server"]
    )
    env = {name: os.environ[name] for name in SERVER_ENV if name in os.environ}
    if database is not None:
        env["MCP_DATABASE"] = database
    if env:
        connection["env"] = env
    return connection


def http_connection(url: str = DEFAULT_HTTP_URL) -> StreamableHttpConnection:
    """Connect to an MCP server already running with --transport http."""
    return StreamableHttpConnection(transport="streamable_http", url=url)
