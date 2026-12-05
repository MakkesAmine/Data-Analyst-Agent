"""Approach A: one model call writes the query from the whole schema (no agent).

The prompt is BIRD Mini-Dev's own baseline prompt, rebuilt from the public code of the
bird-bench/mini_dev repository (llm/src/prompt.py and table_schema.py): the tables as
CREATE TABLE statements without example rows, the question, the external knowledge, then the
fixed instructions. Column names keep the backticks of that code, as published.
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage
from langchain_core.runnables import Runnable
from psycopg import Connection

from agent_api.structured import RunStats, ask_text, extract_sql

PROMPT_NAME = "bird_oneshot"
PROMPT_VERSION = 1
DIALECT = "PostgreSQL"

_HAS_SCOPES = "SELECT to_regclass('meta.table_scope') IS NOT NULL"
_SCOPED_TABLES = "SELECT table_name FROM meta.table_scope WHERE scope = %s ORDER BY table_name"
_ALL_TABLES = (
    "SELECT table_name FROM information_schema.tables"
    " WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"
)
_COLUMNS = (
    "SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns"
    " WHERE table_schema = 'public' AND table_name = ANY(%s)"
    " ORDER BY table_name, ordinal_position"
)


def _create_table(name: str, columns: list[tuple[str, str, str]]) -> str:
    lines = [f"CREATE TABLE {name}\n("]
    for index, (column, data_type, nullable) in enumerate(columns):
        line = f" `{column}` {data_type.upper()} {'NULL' if nullable == 'YES' else 'NOT NULL'}"
        lines.append(line + ("," if index < len(columns) - 1 else ""))
    lines.append(");")
    return "\n".join(lines)


def bird_schema(conn: Connection, scope: str | None) -> str:
    """The tables of the scope, one CREATE TABLE each; all the tables without scopes (Olist)."""
    has_scopes = conn.execute(_HAS_SCOPES).fetchone()[0]
    if scope is None or not has_scopes:
        tables = [row[0] for row in conn.execute(_ALL_TABLES)]
    else:
        tables = [row[0] for row in conn.execute(_SCOPED_TABLES, (scope,))]
    columns: dict[str, list[tuple[str, str, str]]] = {table: [] for table in tables}
    for table, column, data_type, nullable in conn.execute(_COLUMNS, (tables,)):
        columns[table].append((column, data_type, nullable))
    return "\n\n".join(_create_table(table, columns[table]) for table in tables)


def oneshot_prompt(schema: str, question: str, evidence: str) -> str:
    knowledge = " and understanding External Knowledge" if evidence else ""
    comment = (
        f"-- Using valid {DIALECT}{knowledge}, answer the following questions for the tables"
        f" provided above.\n-- {question}\n"
        + (f"-- External Knowledge: {evidence}" if evidence else "")
    )
    cot = f"\nGenerate the {DIALECT} for the above question after thinking step by step: "
    instructions = (
        "\n\nIn your response, you do not need to mention your intermediate steps.\n"
        "Do not include any comments in your response.\n"
        "Do not need to start with the symbol ```\n"
        f"You only need to return the result {DIALECT} SQL code\n"
        "start from SELECT\n"
    )
    return "\n\n".join([schema, comment, cot, instructions])


async def answer_oneshot(llm: Runnable, prompt: str) -> tuple[str, RunStats]:
    reply, stats = await ask_text(llm, [HumanMessage(prompt)])
    return extract_sql(reply.text), stats
