"""Read-only query execution for the MCP tools.

Every query runs in a READ ONLY transaction that is always rolled back, with a statement
timeout, through a server-side cursor that fetches only the rows the caller can use: a
million-row result never reaches this process. The cursor (DECLARE ... CURSOR) only accepts
SELECT and VALUES, one more barrier behind the SQL guard. Connections are reset (DISCARD ALL)
each time they return to the pool, so nothing a query leaves on its session reaches the next one.

The pool is synchronous: psycopg's async mode does not work with Windows' default event loop.
The async MCP tools call this code in a worker thread.
"""

from __future__ import annotations

import math
import time
from datetime import date, timedelta
from datetime import time as clock_time
from decimal import Decimal

import psycopg
from psycopg import errors
from psycopg.abc import Params, Query
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from mcp_server.config import ServerSettings

MAX_ROWS_CAP = 1000

type JSONValue = str | int | float | bool | None | list[JSONValue]


class QueryResult(BaseModel):
    columns: list[str]
    rows: list[list[JSONValue]]
    row_count: int  # rows returned, at most max_rows
    truncated: bool  # True when the query had more rows than were returned
    elapsed_ms: int


class QueryFailed(Exception):
    """PostgreSQL refused or stopped the query; the message is meant for the model."""

    def __init__(self, message: str, sqlstate: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.sqlstate = sqlstate


def _reset(conn: psycopg.Connection) -> None:
    conn.execute("DISCARD ALL")


def make_pool(settings: ServerSettings, *, max_size: int = 4) -> ConnectionPool:
    """analyst_ro connections in autocommit mode, reset each time they return to the pool."""
    return ConnectionPool(
        settings.conninfo(),
        min_size=1,
        max_size=max_size,
        kwargs={"autocommit": True},
        reset=_reset,
        open=True,
        name="analyst_ro",
    )


def to_jsonable(value: object) -> JSONValue:
    """Turn a PostgreSQL value into something JSON can carry, without losing its meaning."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None  # JSON has no NaN or infinity
    if isinstance(value, date | clock_time):  # datetime is a date too
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, bytes | bytearray | memoryview):
        return f"<{len(bytes(value))} bytes>"
    if isinstance(value, list | tuple):
        return [to_jsonable(item) for item in value]
    return str(value)


def _first_line(error: psycopg.Error) -> str:
    text = str(error).strip()
    return text.splitlines()[0] if text else type(error).__name__


def run_readonly(
    pool: ConnectionPool,
    sql: Query,
    params: Params | None = None,
    *,
    max_rows: int = 50,
    timeout_s: float = 15.0,
) -> QueryResult:
    """Run one query read-only; return at most max_rows rows (capped at 1,000).

    params is only for this server's own queries. A query written by the model comes without
    params, so psycopg leaves its % signs (LIKE 'sao%', 10 % 3) as written.
    """
    limit = max(1, min(max_rows, MAX_ROWS_CAP))
    started = time.perf_counter()
    try:
        with pool.connection() as conn, conn.transaction(force_rollback=True):
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (f"{round(timeout_s * 1000)}ms",),
            )
            with conn.cursor(name="readonly_query") as cursor:
                cursor.execute(sql, params)
                columns = [column.name for column in cursor.description or []]
                fetched = cursor.fetchmany(limit + 1)
    except errors.QueryCanceled as error:
        raise QueryFailed(f"query took longer than {timeout_s:g} s", error.sqlstate) from error
    except psycopg.Error as error:
        raise QueryFailed(_first_line(error), error.sqlstate) from error
    rows = [[to_jsonable(value) for value in row] for row in fetched[:limit]]
    return QueryResult(
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=len(fetched) > limit,
        elapsed_ms=round((time.perf_counter() - started) * 1000),
    )
