"""Catalog tools: what the agent can learn about the database before it writes SQL.

A table or column name from the model is never pasted into SQL. It is first matched against
the catalog (the exact name, or the same name with another case if only one exists), then
quoted with psycopg's sql.Identifier. Catalog queries read pg_catalog with bound parameters,
and every query goes through run_readonly: read-only, with a timeout.
"""

from __future__ import annotations

import difflib
from collections.abc import Sequence

from psycopg import sql
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from mcp_server.db import MAX_ROWS_CAP, JSONValue, run_readonly

SAMPLE_LIMIT_CAP = 50
SAMPLE_TEXT_MAX = 100

# Tables of the public schema that the connected role can read.
_TABLES = """
SELECT c.relname, obj_description(c.oid, 'pg_class'), greatest(c.reltuples, 0)::bigint
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND has_table_privilege(c.oid, 'SELECT')
ORDER BY c.relname
"""

_HAS_SCOPES = "SELECT to_regclass('meta.table_scope') IS NOT NULL"

_SCOPES = "SELECT table_name, scope FROM meta.table_scope"

_COLUMNS = """
SELECT a.attname,
       format_type(a.atttypid, a.atttypmod),
       NOT a.attnotnull,
       coalesce(a.attnum = ANY (pk.conkey), false),
       (SELECT f.relname || '.' || fa.attname
          FROM pg_constraint fk
          JOIN pg_class f ON f.oid = fk.confrelid
          JOIN pg_attribute fa ON fa.attrelid = fk.confrelid
           AND fa.attnum = fk.confkey[array_position(fk.conkey, a.attnum)]
         WHERE fk.conrelid = c.oid AND fk.contype = 'f' AND a.attnum = ANY (fk.conkey)
         ORDER BY fk.conname
         LIMIT 1),
       col_description(c.oid, a.attnum)
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
LEFT JOIN pg_constraint pk ON pk.conrelid = c.oid AND pk.contype = 'p'
WHERE n.nspname = 'public' AND c.relname = %s
ORDER BY a.attnum
"""


class UnknownObjectError(ValueError):
    """A table, column or scope that is not in the catalog; the message suggests close names."""


class TableInfo(BaseModel):
    name: str
    scope: str | None  # None when the database has no scopes (Olist)
    description: str | None
    row_estimate: int  # from the planner's statistics, 0 if the table was never analyzed


class ColumnInfo(BaseModel):
    name: str
    type: str
    nullable: bool
    primary_key: bool
    references: str | None  # "table.column" when the column is a foreign key
    description: str | None


class TableDescription(BaseModel):
    name: str
    description: str | None
    columns: list[ColumnInfo]


class ValueCount(BaseModel):
    value: JSONValue
    count: int


def match_name(name: str, known: Sequence[str], kind: str, *, within: str = "") -> str:
    """Return the catalog's spelling of name, or raise UnknownObjectError with close names."""
    if name in known:
        return name
    same = [candidate for candidate in known if candidate.casefold() == name.casefold()]
    if len(same) == 1:
        return same[0]
    if not same:
        by_folded = {candidate.casefold(): candidate for candidate in known}
        close = difflib.get_close_matches(name.casefold(), list(by_folded), n=5)
        same = [by_folded[candidate] for candidate in close]
    hint = f"close names: {', '.join(same)}" if same else "call list_tables to see the tables"
    raise UnknownObjectError(f"unknown {kind} {name!r}{within}; {hint}")


def _table_rows(pool: ConnectionPool) -> list[list[JSONValue]]:
    return run_readonly(pool, _TABLES, max_rows=MAX_ROWS_CAP).rows


def _resolve_table(pool: ConnectionPool, table: str) -> tuple[str, str | None]:
    """The table's exact name and its description."""
    rows = _table_rows(pool)
    name = match_name(table, [str(row[0]) for row in rows], "table")
    description = next(row[1] for row in rows if row[0] == name)
    return name, None if description is None else str(description)


def list_tables(pool: ConnectionPool, scope: str | None = None) -> list[TableInfo]:
    """The readable tables of the public schema, optionally only those of one scope."""
    scopes: dict[str, str] = {}
    if run_readonly(pool, _HAS_SCOPES).rows == [[True]]:
        rows = run_readonly(pool, _SCOPES, max_rows=MAX_ROWS_CAP).rows
        scopes = {str(table): str(table_scope) for table, table_scope in rows}
    tables = [
        TableInfo(
            name=str(name),
            scope=scopes.get(str(name)),
            description=None if description is None else str(description),
            row_estimate=int(str(estimate)),
        )
        for name, description, estimate in _table_rows(pool)
    ]
    if scope is None or not scopes:
        return tables
    known = sorted(set(scopes.values()))
    try:
        wanted = match_name(scope, known, "scope")
    except UnknownObjectError:
        raise UnknownObjectError(
            f"unknown scope {scope!r}; known scopes: {', '.join(known)}"
        ) from None
    return [table for table in tables if table.scope == wanted]


def describe_table(pool: ConnectionPool, table: str) -> TableDescription:
    """The table's description and its columns: type, nullability, keys and descriptions."""
    name, description = _resolve_table(pool, table)
    rows = run_readonly(pool, _COLUMNS, (name,), max_rows=MAX_ROWS_CAP).rows
    columns = [
        ColumnInfo(
            name=str(column),
            type=str(type_name),
            nullable=bool(nullable),
            primary_key=bool(primary_key),
            references=None if references is None else str(references),
            description=None if column_description is None else str(column_description),
        )
        for column, type_name, nullable, primary_key, references, column_description in rows
    ]
    return TableDescription(name=name, description=description, columns=columns)


def sample_values(
    pool: ConnectionPool, table: str, column: str, limit: int = 10
) -> list[ValueCount]:
    """The most frequent non-null values of a column, with their counts (at most 50)."""
    described = describe_table(pool, table)
    column_name = match_name(
        column,
        [known.name for known in described.columns],
        "column",
        within=f" in table {described.name!r}",
    )
    size = max(1, min(limit, SAMPLE_LIMIT_CAP))
    query = sql.SQL(
        "SELECT {column}, count(*) FROM {table} WHERE {column} IS NOT NULL"
        " GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {size}"
    ).format(
        column=sql.Identifier(column_name),
        table=sql.Identifier("public", described.name),
        size=sql.Literal(size),
    )
    rows = run_readonly(pool, query, max_rows=size).rows
    return [ValueCount(value=_shortened(value), count=int(str(count))) for value, count in rows]


def _shortened(value: JSONValue) -> JSONValue:
    if isinstance(value, str) and len(value) > SAMPLE_TEXT_MAX:
        return value[: SAMPLE_TEXT_MAX - 1] + "…"
    return value
