"""The MCP server: four read-only tools over one PostgreSQL database.

Three tools explore the catalog (list_tables, describe_table, sample_values); the fourth runs a
query (run_readonly_query), which goes through the SQL guard before it reaches the database.
A refused or failed call comes back as a tool error whose text tells the model what to fix:
"refused: ...", "query failed: ..." or "unknown ...".

Each answer carries structured output (with its JSON schema) and the same JSON as compact
text. Most clients show the model the text: indented JSON would cost far more tokens.

The database code is synchronous: each call runs in a worker thread, so a slow query never
blocks the server's event loop.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Annotated

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from mcp_server import catalog
from mcp_server.catalog import TableDescription, TableInfo, UnknownObjectError, ValueCount
from mcp_server.config import LogLevel
from mcp_server.db import MAX_ROWS_CAP, QueryFailed, QueryResult, run_readonly
from mcp_server.sql_guard import UnsafeSQLError, check_sql

SERVER_NAME = "data-analyst"

INSTRUCTIONS = (
    "Read-only access to one PostgreSQL database. Explore it with list_tables, describe_table"
    " and sample_values, then answer with run_readonly_query. Every tool only reads."
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)


class TableList(BaseModel):
    tables: list[TableInfo]


class ValueList(BaseModel):
    values: list[ValueCount]


def _reply(answer: BaseModel) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=answer.model_dump_json())],
        structuredContent=answer.model_dump(mode="json"),
    )


async def _in_thread[T](function: Callable[..., T], *args: object, **kwargs: object) -> T:
    """Run blocking database code in a worker thread; turn known errors into tool errors."""
    try:
        return await anyio.to_thread.run_sync(functools.partial(function, *args, **kwargs))
    except UnsafeSQLError as error:
        raise ToolError(f"refused: {error}") from error
    except QueryFailed as error:
        raise ToolError(f"query failed: {error.message}") from error
    except UnknownObjectError as error:
        raise ToolError(str(error)) from error


def build_server(
    pool: ConnectionPool,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    log_level: LogLevel = "INFO",
) -> FastMCP:
    """The data-analyst server; host and port are only used by the HTTP transport."""
    server = FastMCP(
        SERVER_NAME, instructions=INSTRUCTIONS, host=host, port=port, log_level=log_level
    )

    @server.tool(annotations=READ_ONLY)
    async def list_tables(
        scope: Annotated[
            str | None,
            Field(description="Only list the tables of this scope (BIRD databases only)."),
        ] = None,
    ) -> Annotated[CallToolResult, TableList]:
        """List the tables you can query: name, description and estimated row count.

        In the BIRD database each table also has a scope, the original database it comes from;
        a question only needs the tables of one scope. Start here.
        """
        return _reply(TableList(tables=await _in_thread(catalog.list_tables, pool, scope)))

    @server.tool(annotations=READ_ONLY)
    async def describe_table(
        table: Annotated[str, Field(description="Table name, as list_tables shows it.")],
    ) -> Annotated[CallToolResult, TableDescription]:
        """Describe one table: each column's type, whether it can be NULL, primary and foreign
        keys, and what the column means. Call it before writing SQL that uses the table."""
        return _reply(await _in_thread(catalog.describe_table, pool, table))

    @server.tool(annotations=READ_ONLY)
    async def sample_values(
        table: Annotated[str, Field(description="Table name.")],
        column: Annotated[str, Field(description="Column name, as describe_table shows it.")],
        limit: Annotated[
            int, Field(ge=1, le=catalog.SAMPLE_LIMIT_CAP, description="How many values.")
        ] = 10,
    ) -> Annotated[CallToolResult, ValueList]:
        """Show the most frequent non-null values of a column, with their counts.

        Use it to learn how values are written before filtering on them (for example
        'delivered' or 'SP'). Long texts are cut to 100 characters and end with '…'.
        """
        values = await _in_thread(catalog.sample_values, pool, table, column, limit)
        return _reply(ValueList(values=values))

    @server.tool(annotations=READ_ONLY)
    async def run_readonly_query(
        sql: Annotated[str, Field(description="One PostgreSQL SELECT statement.")],
        max_rows: Annotated[
            int, Field(ge=1, le=MAX_ROWS_CAP, description="Most rows to return.")
        ] = 50,
    ) -> Annotated[CallToolResult, QueryResult]:
        """Run one read-only PostgreSQL SELECT and return its columns and rows.

        Only a single SELECT is accepted (WITH, UNION and subqueries are fine). Writes, several
        statements and server functions such as pg_sleep are refused. truncated is true when
        the query had more rows than max_rows. A query stops after 15 seconds. Quote names
        that have capitals or spaces with double quotes, for example "County Name".
        """

        def checked_and_run() -> QueryResult:
            return run_readonly(pool, check_sql(sql), max_rows=max_rows)

        return _reply(await _in_thread(checked_and_run))

    return server
