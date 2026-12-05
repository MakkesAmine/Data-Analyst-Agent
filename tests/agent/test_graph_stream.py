"""Tests for the stream of steps that the command line and the API show as the agent works.

Same setup as test_graph_full.py: a ScriptedModel and the real MCP server connected in memory
to the synthetic mini Olist (mcp_test).
"""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from support.fake_model import ScriptedModel
from support.mcp_memory import in_memory_database

from agent_api.graph import AgentContext, StepDone, build_graph, stream_question
from agent_api.state import AgentAnswer, Clarification

STATES_SQL = "SELECT customer_state, count(*) AS customers FROM customers GROUP BY 1"
TABLES = '{"tables": ["customers"]}'
BAR = '{"kind": "bar", "x": "customer_state", "y": "customers"}'
EXPLANATION = "SP compte 2 clients, et RJ en compte 1."
CHOICES = ["par nombre de clients", "par nombre de commandes"]


def understood(kind="clear", **extra):
    return json.dumps(
        {
            "kind": kind,
            "language": "fr",
            "restated": "Combien de clients par État ?",
            "clarification": extra.get("clarification"),
            "choices": extra.get("choices", []),
        },
        ensure_ascii=False,
    )


async def collect(pool, answers, payload, graph):
    model = ScriptedModel(answers=answers)
    async with in_memory_database(pool) as db:
        context = AgentContext(models=[model], db=db, mode="full", explore=False)
        stream = stream_question(graph, payload, context=context, thread_id="t")
        return [event async for event in stream]


@pytest.mark.db
async def test_each_step_then_the_answer(ro_pool):
    graph = build_graph(checkpointer=InMemorySaver())
    answers = [understood(), TABLES, STATES_SQL, BAR, EXPLANATION]
    events = await collect(ro_pool, answers, {"question": "Combien de clients par État ?"}, graph)
    *steps, outcome = events
    assert all(isinstance(event, StepDone) and event.seconds >= 0 for event in steps)
    assert [event.step for event in steps] == [
        "start",
        "understand",
        "choose_tables",
        "write_sql",
        "verify",
        "execute",
        "choose_chart",
        "explain",
        "finish",
    ]
    assert isinstance(outcome, AgentAnswer)
    assert (outcome.status, outcome.explanation) == ("answered", EXPLANATION)


@pytest.mark.db
async def test_a_clarification_ends_the_stream_and_the_choice_resumes_it(ro_pool):
    graph = build_graph(checkpointer=InMemorySaver())
    ambiguous = understood("ambiguous", clarification="Selon quoi ?", choices=CHOICES)
    first = await collect(ro_pool, [ambiguous], {"question": "Les meilleurs États ?"}, graph)
    assert [event.step for event in first[:-1]] == ["start", "understand"]
    assert first[-1] == Clarification(question="Selon quoi ?", choices=CHOICES)

    answers = [TABLES, STATES_SQL, BAR, EXPLANATION]
    second = await collect(ro_pool, answers, Command(resume=CHOICES[0]), graph)
    assert second[0].step == "clarify"
    assert isinstance(second[-1], AgentAnswer)
    assert second[-1].status == "answered"
