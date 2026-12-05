"""SQL guard: accept one read-only query, refuse everything else, before it reaches PostgreSQL.

This is one layer among several: the read-only role, its permissions and the read-only
transaction still stop anything the guard misses. Its error messages are sent back to the
model, so they say in plain English what to change.

The query that runs is the caller's own text (trimmed), never a version rewritten by sqlglot,
so that the guard cannot change what the query means.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

DIALECT = "postgres"

# Functions that change settings, sleep, read server files, signal other sessions, write
# sequences, or run a query given as text (which the guard could not inspect).
DENIED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "set_config",
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_notify",
        "nextval",
        "setval",
        "query_to_xml",
        "query_to_xmlschema",
        "query_to_xml_and_xmlschema",
        "cursor_to_xml",
    }
)
# Families: large objects, links to other databases, advisory locks, server files,
# replication.
DENIED_PREFIXES: tuple[str, ...] = (
    "lo_",
    "dblink",
    "pg_advisory",
    "pg_try_advisory",
    "pg_file_",
    "pg_logical_",
    "pg_replication_",
    "pg_create_",
    "pg_drop_",
)

READ_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
WRITES = (exp.Insert, exp.Update, exp.Delete, exp.Merge)


class UnsafeSQLError(ValueError):
    """The query is refused; the message says why, in words the model can act on."""


def _function_name(node: exp.Func) -> str:
    # Functions sqlglot does not know are Anonymous; a schema prefix (pg_catalog.) is dropped.
    name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
    return name.lower()


def _denied(name: str) -> bool:
    return name in DENIED_FUNCTIONS or name.startswith(DENIED_PREFIXES)


def _without_trailing_semicolons(sql: str) -> str:
    """The text up to its last token: drops trailing semicolons, spaces and comments."""
    tokens = Dialect.get_or_raise(DIALECT).tokenize(sql)
    kept = [token for token in tokens if token.token_type != TokenType.SEMICOLON]
    return sql[: kept[-1].end + 1].strip() if kept else ""


def check_sql(sql: str) -> str:
    """Return the query to run (trimmed, no trailing ';'), or raise UnsafeSQLError."""
    try:
        text = _without_trailing_semicolons(sql)
        statements = [tree for tree in sqlglot.parse(text, read=DIALECT) if tree is not None]
    except SqlglotError as error:
        first_line = str(error).splitlines()[0] if str(error) else type(error).__name__
        raise UnsafeSQLError(f"could not parse the query as PostgreSQL: {first_line}") from error

    if not statements:
        raise UnsafeSQLError("empty query: send one SELECT statement")
    if len(statements) > 1:
        raise UnsafeSQLError(f"only one statement is allowed, found {len(statements)}")
    tree = statements[0]

    write = tree.find(*WRITES)
    if write is not None:
        raise UnsafeSQLError(f"write operations are not allowed (found {write.key.upper()})")
    if tree.find(exp.Into) is not None:
        raise UnsafeSQLError("SELECT ... INTO creates a table: it is not allowed")
    if tree.find(exp.Lock) is not None:
        raise UnsafeSQLError("row locks (FOR UPDATE, FOR SHARE) are not allowed")
    root = tree
    while isinstance(root, exp.Subquery):  # "(SELECT ...)": a query in parentheses
        root = root.this
    if not isinstance(root, READ_ROOTS):
        found = root.this if isinstance(root, exp.Command) else root.key
        raise UnsafeSQLError(f"only SELECT queries are allowed (found {str(found).upper()})")

    for node in tree.find_all(exp.Func):
        name = _function_name(node)
        if _denied(name):
            raise UnsafeSQLError(f"function {name} is not allowed")
    return text
