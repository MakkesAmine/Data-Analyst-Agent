"""Execution accuracy (EX), the official BIRD rule: the predicted query is right when it returns
the same set of rows as the reference query (order and repeated rows do not count).

Both queries run with the read-only role and its 15 s timeout. The predicted one goes through
the SQL guard first, as in the agent; the whole result is read, without the agent's row limit.
"""

from __future__ import annotations

import json
from typing import Any

import psycopg
from pydantic import BaseModel, Field

from mcp_server.sql_guard import UnsafeSQLError, check_sql


class Execution(BaseModel):
    ok: bool
    rows: list[tuple[Any, ...]] = Field(default_factory=list)
    error: str | None = None


class Score(BaseModel):
    ex: int  # 1 or 0
    error: str | None = None  # why the predicted query has no result
    gold_error: str | None = None  # the reference query failed: the question cannot be scored


def _hashable(value: Any) -> Any:
    """Arrays and JSON values become tuples and text, so rows can go in a set."""
    if isinstance(value, list | tuple):
        return tuple(_hashable(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, default=str)
    return value


def execute(conn: psycopg.Connection, sql: str | None, *, guard: bool = True) -> Execution:
    if not sql or not sql.strip():
        return Execution(ok=False, error="no SQL")
    if guard:
        try:
            check_sql(sql)
        except UnsafeSQLError as error:
            return Execution(ok=False, error=f"refused: {error}")
    try:
        rows = conn.execute(sql).fetchall()
    except psycopg.Error as error:
        first_line = str(error).strip().splitlines()[0] if str(error).strip() else ""
        return Execution(ok=False, error=f"{type(error).__name__}: {first_line}")
    return Execution(ok=True, rows=[tuple(_hashable(value) for value in row) for row in rows])


def same_result(predicted: Execution, gold: Execution) -> bool:
    return predicted.ok and gold.ok and set(predicted.rows) == set(gold.rows)


def score(conn: psycopg.Connection, predicted_sql: str | None, gold_sql: str) -> Score:
    gold = execute(conn, gold_sql, guard=False)
    predicted = execute(conn, predicted_sql)
    return Score(
        ex=int(same_result(predicted, gold)),
        error=predicted.error,
        gold_error=gold.error,
    )
