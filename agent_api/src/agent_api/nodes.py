"""The steps of the graph. Each step reads the state and returns what it changes.

The step names are stable: the API streams them live (phase 5). The model only writes JSON
or SQL here; the graph itself lists the tables and runs the queries, and the SQL guard checks
every query before it is sent to the MCP server.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage
from langchain_core.runnables import Runnable
from langgraph.runtime import Runtime
from pydantic import BaseModel

from agent_api.database import EXPLORE_TOOLS, schema_text, short_description
from agent_api.llm import with_rotation
from agent_api.prompts import load_prompt
from agent_api.state import HISTORY_TURNS, AgentContext, AgentState, Turn
from agent_api.structured import RunStats, ask_json, ask_text, extract_sql
from mcp_server.sql_guard import UnsafeSQLError, check_sql

logger = logging.getLogger(__name__)

MAX_CORRECTIONS = 2
EXPLORE_MAX_CALLS = 3
EXPLORE_MAX_ROUNDS = 3
NOTE_MAX_CHARS = 1500
QUERY_MAX_ROWS = 1000
NONE = "none"  # how the prompts write a missing value
EMPTY_RESULT_PROBLEM = (
    "The query ran but returned no rows. Check how the values in the filters are written"
    " and whether a filter is too strict. If no rows is the right answer, send the same"
    " query again."
)

UNAVAILABLE_TOOL = "is not available here: use describe_table or sample_values."

type Update = dict[str, Any]


class TableChoice(BaseModel):
    tables: list[str]


# Helpers


def _stats(state: AgentState) -> RunStats:
    return RunStats(**state.get("stats", {}))


def _llm(context: AgentContext) -> Runnable:
    return with_rotation(context.models)


def _question(state: AgentState) -> str:
    return state.get("restated") or state["question"]


def _or_none(text: str | None) -> str:
    return text if text else NONE


def _previous(state: AgentState) -> str:
    history = state.get("history") or []
    if not history:
        return NONE
    turn = history[-1]
    return f"Question: {turn['question']}\nSQL: {turn['sql']}"


def tables_text(tables: Sequence[Mapping[str, Any]]) -> str:
    """The list of tables shown to the model: one line per table, with its description."""
    lines = []
    for table in tables:
        description = short_description(table.get("description"))
        lines.append(f"- {table['name']}: {description}" if description else f"- {table['name']}")
    return "\n".join(lines)


def match_tables(wanted: Sequence[str], known: Sequence[str]) -> list[str]:
    """The known tables among the model's choice, compared without case, without repeats."""
    by_key = {name.casefold(): name for name in known}
    chosen: list[str] = []
    for name in wanted:
        match = by_key.get(name.strip().strip('"').casefold())
        if match is not None and match not in chosen:
            chosen.append(match)
    return chosen


def same_query(first: str, second: str) -> bool:
    """Equal but for case and spaces; the text inside quotes '...' must stay the same."""

    def normalized(sql: str) -> str:
        parts = sql.strip().rstrip(";").split("'")
        return "'".join(
            " ".join(part.split()).casefold() if index % 2 == 0 else part
            for index, part in enumerate(parts)
        )

    return normalized(first) == normalized(second)


# Steps


async def start(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """Forget everything about the previous question, except the conversation history."""
    return {
        "mode": runtime.context.mode,
        "explore": runtime.context.explore,
        "history": state.get("history") or [],
        "language": None,
        "restated": None,
        "tables": [],
        "schema": "",
        "notes": [],
        "sql": None,
        "previous_sql": None,
        "error": None,
        "result": None,
        "status": None,
        "chart": None,
        "explanation": None,
        "stats": RunStats().model_dump(),
    }


async def choose_tables(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """The model picks the tables; unknown names are dropped, and none valid means all."""
    db = runtime.context.db
    listed = await db.list_tables(state.get("scope"))
    prompt = load_prompt("choose_tables").render(
        tables=tables_text(listed),
        evidence=_or_none(state.get("evidence")),
        question=_question(state),
    )
    choice, used = await ask_json(_llm(runtime.context), [HumanMessage(prompt)], TableChoice)
    names = [table["name"] for table in listed]
    tables = match_tables(choice.tables if choice else [], names) or names
    return {
        "tables": tables,
        "schema": schema_text(await db.describe(tables)),
        "stats": (_stats(state) + used).model_dump(),
    }


async def explore(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """The model may check the data with describe_table and sample_values: 3 calls at most.

    Each result becomes a note for write_sql. If the model cannot call tools, the SQL is
    written without notes.
    """
    context = runtime.context
    stats = _stats(state)
    notes: list[str] = []
    try:
        llm = with_rotation(
            [model.bind_tools(context.db.explore_tools) for model in context.models]
        )
        prompt = load_prompt("explore").render(
            schema=state["schema"],
            evidence=_or_none(state.get("evidence")),
            question=_question(state),
        )
        messages: list[BaseMessage] = [HumanMessage(prompt)]
        for _ in range(EXPLORE_MAX_ROUNDS):
            reply, used = await ask_text(llm, messages)
            stats = stats + used
            if not reply.tool_calls:
                break
            messages.append(reply)
            for call in reply.tool_calls:
                if len(notes) == EXPLORE_MAX_CALLS:
                    break
                if call["name"] not in EXPLORE_TOOLS:
                    refusal = f"{call['name']} {UNAVAILABLE_TOOL}"
                    messages.append(ToolMessage(refusal, tool_call_id=call["id"]))
                    continue
                result = await context.db.call(call["name"], call["args"])
                text = result.text[:NOTE_MAX_CHARS]
                arguments = json.dumps(call["args"], ensure_ascii=False)
                notes.append(f"{call['name']} {arguments}: {text}")
                stats = stats + RunStats(explore_calls=1)
                messages.append(ToolMessage(text, tool_call_id=call["id"]))
            if len(notes) == EXPLORE_MAX_CALLS:
                break
    except Exception as error:
        logger.warning("exploration skipped: %s: %s", type(error).__name__, error)
        notes = []
    return {"notes": notes, "stats": stats.model_dump()}


async def write_sql(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """Write the query; for a correction, the model also sees its last query and the problem."""
    correcting = state.get("error") is not None
    prompt = load_prompt("write_sql").render(
        schema=state["schema"],
        evidence=_or_none(state.get("evidence")),
        notes="\n".join(state.get("notes") or []) or NONE,
        previous=_previous(state),
        question=_question(state),
        attempt=state["sql"] if correcting else NONE,
        problem=state["error"] if correcting else NONE,
    )
    reply, used = await ask_text(_llm(runtime.context), [HumanMessage(prompt)])
    stats = _stats(state) + used + RunStats(corrections=int(correcting))
    return {
        "sql": extract_sql(reply.text),
        "previous_sql": state.get("sql") if correcting else None,
        "error": None,
        "result": None,
        "stats": stats.model_dump(),
    }


async def verify(state: AgentState) -> Update:
    """The SQL guard, without any model: a refused query never reaches the MCP server."""
    try:
        check_sql(state["sql"] or "")
    except UnsafeSQLError as error:
        return {"error": f"refused: {error}"}
    return {"error": None}


def _empty_is_an_answer(state: AgentState) -> bool:
    """No rows can be right: when the model sends the same query again, or at the last try."""
    if _stats(state).corrections >= MAX_CORRECTIONS:
        return True
    previous = state.get("previous_sql")
    return previous is not None and same_query(previous, state["sql"] or "")


async def execute(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    result = await runtime.context.db.run_query(state["sql"] or "", QUERY_MAX_ROWS)
    if not result.ok or result.data is None:
        return {"error": result.text, "result": None}
    data = result.data
    if not data["rows"] and not _empty_is_an_answer(state):
        return {"error": EMPTY_RESULT_PROBLEM, "result": None}
    columns = ("columns", "rows", "row_count", "truncated")
    return {"error": None, "result": {key: data[key] for key in columns}}


async def finish(state: AgentState) -> Update:
    """Set the status, and keep an answered question for the next one."""
    status = state.get("status") or ("failed" if state.get("error") else "answered")
    update: Update = {"status": status}
    if status == "answered" and state.get("sql"):
        turn = Turn(question=state["question"], sql=state["sql"] or "").model_dump()
        update["history"] = [*(state.get("history") or []), turn][-HISTORY_TURNS:]
    return update


# Routing


def after_choose_tables(state: AgentState) -> str:
    return "explore" if state.get("explore") else "write_sql"


def _correct_or_finish(state: AgentState) -> str:
    return "write_sql" if _stats(state).corrections < MAX_CORRECTIONS else "finish"


def after_verify(state: AgentState) -> str:
    return "execute" if state.get("error") is None else _correct_or_finish(state)


def after_execute(state: AgentState) -> str:
    return "finish" if state.get("error") is None else _correct_or_finish(state)
