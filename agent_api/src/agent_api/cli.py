"""Ask the agent one question from the terminal.

  uv run python -m agent_api.cli "Combien de commandes ont été livrées en 2017 ?"
  uv run python -m agent_api.cli "How many heroes are there?" --database bird --scope superhero
  uv run python -m agent_api.cli "..." --model ollama:qwen2.5-coder:7b

The command starts the MCP server itself, over stdio. The model comes from --model, else from
LLM_MODEL in .env. The fallback models of LLM_FALLBACKS are never used in bench mode: a
benchmark must measure one model only.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_mcp_adapters.sessions import StdioConnection
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from agent_api.database import open_database, stdio_connection
from agent_api.graph import AgentContext, StepDone, build_graph, stream_question
from agent_api.llm import build_models
from agent_api.nodes import rows_text
from agent_api.state import AgentAnswer, Clarification, Mode

SHOWN_ROWS = 10
QUIET_SERVER = {"MCP_LOG_LEVEL": "WARNING"}  # without it, the server logs every request
THREAD_ID = "cli"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m agent_api.cli", description="Ask the data analyst agent one question."
    )
    parser.add_argument("question")
    parser.add_argument(
        "--database",
        help="database the MCP server reads, olist or bird (default: .env, else olist)",
    )
    parser.add_argument("--scope", help="part of the database to use, such as a BIRD database")
    parser.add_argument("--evidence", help="a hint given with the question, as in BIRD")
    parser.add_argument("--mode", choices=("full", "bench", "demo"), default="full")
    parser.add_argument(
        "--no-explore",
        dest="explore",
        action="store_false",
        help="write the SQL without checking the data first",
    )
    parser.add_argument("--model", help="provider:model (default: LLM_MODEL from .env)")
    return parser.parse_args(argv)


def model_specs(mode: Mode, model: str | None, env: Mapping[str, str]) -> list[str]:
    """The models to try, in order: the fallback models are left out in bench mode."""
    primary = (model or env.get("LLM_MODEL", "")).strip()
    if not primary:
        raise ValueError("no model: pass --model provider:model or set LLM_MODEL in .env")
    if mode == "bench":
        return [primary]
    fallbacks = [spec.strip() for spec in env.get("LLM_FALLBACKS", "").split(",")]
    return [primary, *(spec for spec in fallbacks if spec)]


def pick_choice(typed: str, choices: Sequence[str]) -> str:
    """The choice whose number was typed; any other text is the user's own answer."""
    text = typed.strip()
    if text.isdigit() and 1 <= int(text) <= len(choices):
        return choices[int(text) - 1]
    return text


def _indented(text: str) -> str:
    return "\n".join(f"  {line}" for line in text.splitlines())


def show(answer: AgentAnswer, seconds: float) -> None:
    print(f"status: {answer.status}")
    if answer.sql:
        print(f"SQL:\n{_indented(answer.sql)}")
    if answer.status == "answered":
        shown = answer.rows[:SHOWN_ROWS]
        count = f"more than {answer.row_count}" if answer.truncated else answer.row_count
        print(f"rows: {count} (first {len(shown)} shown)")
        print(_indented(rows_text(answer.columns, shown)))
        if answer.chart is not None:
            chart = answer.chart
            axes = f" (x {chart.x}, y {chart.y})" if chart.x and chart.y else ""
            print(f"chart: {chart.kind}{axes}")
    if answer.status == "failed" and answer.error:
        print(f"error: {answer.error}")
    if answer.explanation:
        print(f"explanation: {answer.explanation}")
    stats = answer.stats
    print(
        f"stats: {stats.llm_calls} model calls, {stats.input_tokens} input tokens,"
        f" {stats.output_tokens} output tokens, {stats.corrections} corrections,"
        f" {stats.explore_calls} explore calls, {stats.format_retries} format retries,"
        f" {seconds:.1f} s"
    )


async def _run(
    graph: CompiledStateGraph, payload: Any, context: AgentContext
) -> tuple[AgentAnswer | Clarification, float]:
    """Run the graph until it ends or pauses; each step is printed with its duration."""
    started = time.perf_counter()
    async for event in stream_question(graph, payload, context=context, thread_id=THREAD_ID):
        if isinstance(event, StepDone):
            print(f"  {event.step:<20}{event.seconds:6.1f} s")
        else:
            outcome = event
    return outcome, time.perf_counter() - started


async def _read_choice(clarification: Clarification) -> str:
    print(clarification.question)
    for number, choice in enumerate(clarification.choices, start=1):
        print(f"  {number}. {choice}")
    while True:
        typed = await asyncio.to_thread(input, "Your choice (number or text): ")
        if choice := pick_choice(typed, clarification.choices):
            return choice


def server_connection(database: str | None = None) -> StdioConnection:
    """The MCP server over stdio; it only writes its warnings to the terminal."""
    connection = stdio_connection(database)
    connection["env"] = {**connection.get("env", {}), **QUIET_SERVER}
    return connection


async def ask_once(args: argparse.Namespace, models: Sequence[BaseChatModel]) -> int:
    payload = {"question": args.question, "scope": args.scope, "evidence": args.evidence}
    async with open_database(server_connection(args.database)) as db:
        context = AgentContext(models=models, db=db, mode=args.mode, explore=args.explore)
        graph = build_graph(checkpointer=InMemorySaver())
        outcome, seconds = await _run(graph, payload, context)
        while isinstance(outcome, Clarification):
            choice = await _read_choice(outcome)
            outcome, more = await _run(graph, Command(resume=choice), context)
            seconds += more
    show(outcome, seconds)
    return 1 if outcome.status == "failed" else 0


def _first_error(error: BaseException) -> BaseException:
    """The first real error inside the groups the MCP client wraps errors in."""
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    return error


def main(
    argv: Sequence[str] | None = None, *, models: Sequence[BaseChatModel] | None = None
) -> int:
    args = parse_args(argv)
    if models is None:
        from dotenv import load_dotenv

        from mcp_server.config import PROJECT_ROOT

        load_dotenv(PROJECT_ROOT / ".env")
        try:
            specs = model_specs(args.mode, args.model, os.environ)
            models = build_models(specs[0], specs[1:])
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        print(f"model: {', '.join(specs)}")
    try:
        return asyncio.run(ask_once(args, models))
    except Exception as error:
        cause = _first_error(error)
        print(f"error: {type(cause).__name__}: {cause}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.exit(main())
