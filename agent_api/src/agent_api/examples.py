"""The examples answered in advance: the interface shows them at once, without a model call.

  uv run python -m agent_api.examples

asks the questions below with the model named in .env and writes examples.json next to this
file. Only the questions the agent answered are kept; check them before publishing.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from agent_api.figures import figure_sources
from agent_api.graph import AgentContext, StepDone, build_graph, stream_question
from agent_api.state import AgentAnswer

QUESTIONS = [
    "Quelles sont les 10 catégories de produits qui rapportent le plus ?",
    "Combien de commandes ont été passées chaque mois en 2017 ?",
    "Which 5 states have the most customers?",
    "How many orders came from each of the 5 cities with the most orders?",
]


def answer_data(answer: AgentAnswer) -> dict[str, Any]:
    """The answer, and the cell of the rows each figure of its explanation comes from."""
    figures = []
    if answer.explanation and answer.language:
        found = figure_sources(answer.explanation, answer.language, answer.rows)
        figures = [figure._asdict() for figure in found]
    return {**answer.model_dump(mode="json"), "figures": figures}


def load_examples(path: Path) -> list[dict[str, Any]]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


async def compute_examples(questions: Sequence[str], context: AgentContext) -> list[dict[str, Any]]:
    """Each answered question, with its steps and its answer as the API streams them."""
    graph = build_graph(checkpointer=InMemorySaver())
    examples = []
    for number, question in enumerate(questions):
        steps: list[dict[str, Any]] = []
        outcome = None
        payload = {"question": question, "scope": None, "evidence": None}
        stream = stream_question(graph, payload, context=context, thread_id=f"example-{number}")
        async for item in stream:
            if isinstance(item, StepDone):
                steps.append(item.model_dump())
            else:
                outcome = item
        if isinstance(outcome, AgentAnswer) and outcome.status == "answered":
            examples.append({"question": question, "steps": steps, "answer": answer_data(outcome)})
        print(f"{question}: {getattr(outcome, 'status', 'clarification')}", file=sys.stderr)
    return examples


def main() -> int:
    import os

    from dotenv import load_dotenv

    from agent_api.api_settings import ApiSettings
    from agent_api.cli import model_specs, server_connection
    from agent_api.database import open_database
    from agent_api.llm import build_models
    from mcp_server.config import PROJECT_ROOT

    load_dotenv(PROJECT_ROOT / ".env")
    settings = ApiSettings()
    specs = model_specs(settings.agent_mode, None, os.environ)
    models = build_models(specs[0], specs[1:])

    async def run() -> list[dict[str, Any]]:
        async with open_database(server_connection(settings.agent_database)) as db:
            context = AgentContext(
                models=models, db=db, mode=settings.agent_mode, explore=settings.agent_explore
            )
            return await compute_examples(QUESTIONS, context)

    examples = asyncio.run(run())
    text = json.dumps(examples, ensure_ascii=False, indent=1)
    settings.examples_file.write_text(text + "\n", encoding="utf-8")
    print(f"{len(examples)} of {len(QUESTIONS)} examples written to {settings.examples_file}")
    return 0 if len(examples) == len(QUESTIONS) else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.exit(main())
