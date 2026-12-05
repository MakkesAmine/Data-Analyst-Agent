"""The steps of the graph. Each step reads the state and returns what it changes.

The step names are stable: the API streams them live (phase 5). The model only writes JSON,
SQL or the explanation here; the graph itself lists the tables and runs the queries, and the
SQL guard checks every query before it is sent to the MCP server.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage
from langchain_core.runnables import Runnable
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from agent_api.charts import ChartChoice, build_chart, column_kinds, rule_choice, validate_choice
from agent_api.database import EXPLORE_TOOLS, schema_text, short_description
from agent_api.figures import FIXED_SENTENCE, unsupported_numbers, without_unsupported
from agent_api.llm import with_rotation
from agent_api.prompts import load_prompt
from agent_api.state import (
    HISTORY_TURNS,
    AgentContext,
    AgentState,
    Clarification,
    Language,
    Turn,
)
from agent_api.structured import RunStats, ask_json, ask_text, extract_sql, strip_thinking
from mcp_server.sql_guard import UnsafeSQLError, check_sql

logger = logging.getLogger(__name__)

MAX_CORRECTIONS = 2
EXPLORE_MAX_CALLS = 3
EXPLORE_MAX_ROUNDS = 3
NOTE_MAX_CHARS = 1500
QUERY_MAX_ROWS = 1000
CHART_ROWS = 5  # rows shown to the model to choose the chart
MODEL_ROWS = 50  # rows shown to the model to explain the result
CLARIFICATION_MAX_CHOICES = 3
NONE = "none"  # how the prompts write a missing value
EMPTY_RESULT_PROBLEM = (
    "The query ran but returned no rows. Check how the values in the filters are written"
    " and whether a filter is too strict. If no rows is the right answer, send the same"
    " query again."
)
UNAVAILABLE_TOOL = "is not available here: use describe_table or sample_values."
LANGUAGE_NAMES: dict[Language, str] = {"fr": "French", "en": "English"}
OFF_TOPIC: dict[Language, str] = {
    "fr": "Je ne peux pas répondre à cette question avec ces données.",
    "en": "I can't answer this question with these data.",
}
FAILED: dict[Language, str] = {
    "fr": "Je n'ai pas réussi à écrire une requête qui fonctionne : voici ma dernière requête"
    " et l'erreur.",
    "en": "I could not write a query that works: here is my last query and the error.",
}
FIRST_STEP = {"full": "understand", "bench": "choose_tables", "demo": "understand_and_choose"}

_FRENCH_LETTERS = re.compile(r"[àâæçéèêëîïôœùûüÿ]")
_FRENCH_WORDS = frozenset(
    "au aux avec combien dans de des du en est et la le les leur moyen moyenne nombre ou par"
    " pour quel quelle quelles quels qui sont sur un une".split()
)
_ENGLISH_WORDS = frozenset(
    "and are average by for how in is many much number of on or per the what which who with".split()
)

type Update = dict[str, Any]


class TableChoice(BaseModel):
    tables: list[str]


class Understanding(BaseModel):
    kind: Literal["clear", "ambiguous", "off_topic"]
    language: Language
    restated: str
    clarification: str | None = None
    choices: list[str] = Field(default_factory=list)


class UnderstandingAndTables(Understanding):
    tables: list[str] = Field(default_factory=list)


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


def guess_language(text: str) -> Language:
    """French or English, from accents and common words; used when understanding fails."""
    lowered = text.casefold()
    if _FRENCH_LETTERS.search(lowered):
        return "fr"
    words = re.findall(r"[a-z]+", lowered)
    french = sum(word in _FRENCH_WORDS for word in words)
    english = sum(word in _ENGLISH_WORDS for word in words)
    return "fr" if french > english else "en"


def tables_text(tables: Sequence[Mapping[str, Any]]) -> str:
    """The list of tables shown to the model: one line per table, with its description."""
    lines = []
    for table in tables:
        description = short_description(table.get("description"))
        lines.append(f"- {table['name']}: {description}" if description else f"- {table['name']}")
    return "\n".join(lines)


def rows_text(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """A line with the column names, then one line per row, values separated by ' | '."""

    def cell(value: Any) -> str:
        if value is None:
            return "NULL"
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

    return "\n".join(" | ".join(cell(value) for value in line) for line in [columns, *rows])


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


def _understanding_update(state: AgentState, understood: Understanding | None) -> Update:
    """What the understanding changes; an invalid answer means a clear question."""
    if understood is None:
        return {"language": guess_language(state["question"]), "restated": state["question"]}
    update: Update = {
        "language": understood.language,
        "restated": understood.restated.strip() or state["question"],
    }
    if understood.kind == "off_topic":
        update |= {"status": "off_topic", "explanation": OFF_TOPIC[understood.language]}
    elif understood.kind == "ambiguous":
        choices = [choice.strip() for choice in understood.choices if choice.strip()]
        question = (understood.clarification or "").strip()
        if question and len(choices) >= 2:
            clarification = Clarification(
                question=question, choices=choices[:CLARIFICATION_MAX_CHOICES]
            )
            update["clarification"] = clarification.model_dump()
    return update


# Steps


async def start(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """Forget everything about the previous question, except the conversation history."""
    return {
        "mode": runtime.context.mode,
        "explore": runtime.context.explore,
        "history": state.get("history") or [],
        "language": None,
        "restated": None,
        "catalog": [],
        "clarification": None,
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


async def understand(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """Restate the question with the previous turn, and say if it is clear, ambiguous or
    off topic. The model sees the tables: without them it cannot tell what is off topic."""
    listed = await runtime.context.db.list_tables(state.get("scope"))
    prompt = load_prompt("understand").render(
        tables=tables_text(listed), previous=_previous(state), question=state["question"]
    )
    understood, used = await ask_json(_llm(runtime.context), [HumanMessage(prompt)], Understanding)
    return {
        "catalog": listed,
        **_understanding_update(state, understood),
        "stats": (_stats(state) + used).model_dump(),
    }


async def understand_and_choose(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """Demo mode: understanding and the choice of tables in one call."""
    db = runtime.context.db
    listed = await db.list_tables(state.get("scope"))
    prompt = load_prompt("understand_and_choose").render(
        tables=tables_text(listed), previous=_previous(state), question=state["question"]
    )
    understood, used = await ask_json(
        _llm(runtime.context), [HumanMessage(prompt)], UnderstandingAndTables
    )
    update: Update = {
        "catalog": listed,
        **_understanding_update(state, understood),
        "stats": (_stats(state) + used).model_dump(),
    }
    if update.get("status") == "off_topic":
        return update
    names = [table["name"] for table in listed]
    tables = match_tables(understood.tables if understood else [], names) or names
    return update | {"tables": tables, "schema": schema_text(await db.describe(tables))}


async def clarify(state: AgentState) -> Update:
    """Pause until the user picks a meaning; the choice is added to the restated question.

    LangGraph runs this step again from its start when the graph resumes: nothing may come
    before interrupt().
    """
    choice = str(interrupt(state["clarification"])).strip()
    return {"restated": f"{_question(state)} ({choice})", "clarification": None}


async def choose_tables(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """The model picks the tables; unknown names are dropped, and none valid means all."""
    db = runtime.context.db
    listed = state.get("catalog") or await db.list_tables(state.get("scope"))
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


async def choose_chart(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """The model picks a kind of chart and two columns; the rules decide when its choice
    does not fit, in demo mode, and for an empty result."""
    result = state["result"] or {}
    columns, rows = result.get("columns", []), result.get("rows", [])
    stats = _stats(state)
    if not rows:
        choice = ChartChoice(kind="table")
    elif state.get("mode") == "demo":
        choice = rule_choice(columns, rows)
    else:
        kinds = column_kinds(columns, rows)
        prompt = load_prompt("choose_chart").render(
            question=_question(state),
            columns="\n".join(f"- {name}: {kind}" for name, kind in kinds.items()),
            rows=rows_text(columns, rows[:CHART_ROWS]),
        )
        picked, used = await ask_json(_llm(runtime.context), [HumanMessage(prompt)], ChartChoice)
        stats = stats + used
        valid = validate_choice(picked, columns, rows) if picked else None
        choice = valid or rule_choice(columns, rows)
    return {"chart": build_chart(choice, columns, rows).model_dump(), "stats": stats.model_dump()}


async def explain(state: AgentState, runtime: Runtime[AgentContext]) -> Update:
    """2 to 4 sentences on the first 50 rows. A number that is not in the result gets the
    explanation written again once; then the sentences that still cite one are removed. An
    empty text (a model that gave its reasoning only) becomes a fixed sentence."""
    result = state["result"] or {}
    columns, shown = result.get("columns", []), result.get("rows", [])[:MODEL_ROWS]
    row_count = result.get("row_count", 0)
    language: Language = state.get("language") or "en"
    question = _question(state)
    permitted_question = f"{state['question']} {question}"  # numbers of both are given

    def prompt(rejected: str) -> HumanMessage:
        return HumanMessage(
            load_prompt("explain").render(
                question=question,
                sql=state["sql"],
                row_count=f"more than {row_count}" if result.get("truncated") else row_count,
                rows=rows_text(columns, shown),
                rejected=rejected,
                language=LANGUAGE_NAMES[language],
            )
        )

    def check(text: str) -> list[str]:
        return unsupported_numbers(text, language, shown, permitted_question, row_count=row_count)

    llm = _llm(runtime.context)
    reply, stats = await ask_text(llm, [prompt(NONE)])
    text = strip_thinking(reply.text).strip()
    rejected = check(text)
    if rejected:
        reply, used = await ask_text(llm, [prompt(", ".join(rejected))])
        stats = stats + used
        text = without_unsupported(
            strip_thinking(reply.text).strip(),
            language,
            shown,
            permitted_question,
            row_count=row_count,
        )
    return {
        "explanation": text or FIXED_SENTENCE[language],
        "stats": (_stats(state) + stats).model_dump(),
    }


async def finish(state: AgentState) -> Update:
    """Set the status, and keep an answered question for the next one."""
    status = state.get("status") or ("failed" if state.get("error") else "answered")
    update: Update = {"status": status}
    if status == "failed" and state.get("mode") != "bench":
        update["explanation"] = FAILED[state.get("language") or "en"]
    if status == "answered" and state.get("sql"):
        turn = Turn(question=_question(state), sql=state["sql"] or "").model_dump()
        update["history"] = [*(state.get("history") or []), turn][-HISTORY_TURNS:]
    return update


# Routing


def after_start(state: AgentState) -> str:
    return FIRST_STEP[state["mode"]]


def _after_a_clear_question(state: AgentState) -> str:
    return "write_sql" if state.get("mode") == "demo" else "choose_tables"


def after_understanding(state: AgentState) -> str:
    if state.get("status") == "off_topic":
        return "finish"
    if state.get("clarification"):
        return "clarify"
    return _after_a_clear_question(state)


def after_clarify(state: AgentState) -> str:
    return _after_a_clear_question(state)


def after_choose_tables(state: AgentState) -> str:
    return "explore" if state.get("explore") else "write_sql"


def _correct_or_finish(state: AgentState) -> str:
    return "write_sql" if _stats(state).corrections < MAX_CORRECTIONS else "finish"


def after_verify(state: AgentState) -> str:
    return "execute" if state.get("error") is None else _correct_or_finish(state)


def after_execute(state: AgentState) -> str:
    if state.get("error") is not None:
        return _correct_or_finish(state)
    return "finish" if state.get("mode") == "bench" else "choose_chart"
