"""The agent's graph: one graph for the three modes, the routing reads the mode.

- Full: start → understand → (clarify) → choose_tables → explore (if on) → write_sql →
  verify → execute → choose_chart → explain → finish.
- Benchmark: start → choose_tables → explore (if on) → write_sql → verify → execute → finish.
- Demo: start → understand_and_choose → (clarify) → write_sql → verify → execute →
  choose_chart (rules only) → explain → finish.

After a refused query, an SQL error or an empty result, the graph goes back to write_sql,
2 times at most; then it gives up honestly with its last query and the error. An off-topic
question goes straight to finish.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Mapping
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from pydantic import BaseModel

from agent_api import nodes
from agent_api.state import AgentAnswer, AgentContext, AgentState, Clarification

__all__ = [
    "AgentContext",
    "StepDone",
    "answer_clarification",
    "ask",
    "build_graph",
    "stream_question",
]


def build_graph(*, checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    """The graph; a question that needs a clarification also needs a checkpointer."""
    graph = StateGraph(AgentState, context_schema=AgentContext)
    for step in (
        nodes.start,
        nodes.understand,
        nodes.understand_and_choose,
        nodes.clarify,
        nodes.choose_tables,
        nodes.explore,
        nodes.write_sql,
        nodes.verify,
        nodes.execute,
        nodes.choose_chart,
        nodes.explain,
        nodes.finish,
    ):
        graph.add_node(step.__name__, step)
    understood = ["finish", "clarify", "choose_tables", "write_sql"]
    graph.add_edge(START, "start")
    graph.add_conditional_edges(
        "start", nodes.after_start, ["understand", "choose_tables", "understand_and_choose"]
    )
    graph.add_conditional_edges("understand", nodes.after_understanding, understood)
    graph.add_conditional_edges("understand_and_choose", nodes.after_understanding, understood)
    graph.add_conditional_edges("clarify", nodes.after_clarify, ["choose_tables", "write_sql"])
    graph.add_conditional_edges(
        "choose_tables", nodes.after_choose_tables, ["explore", "write_sql"]
    )
    graph.add_edge("explore", "write_sql")
    graph.add_edge("write_sql", "verify")
    graph.add_conditional_edges("verify", nodes.after_verify, ["execute", "write_sql", "finish"])
    graph.add_conditional_edges(
        "execute", nodes.after_execute, ["finish", "write_sql", "choose_chart"]
    )
    graph.add_edge("choose_chart", "explain")
    graph.add_edge("explain", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


def _outcome(values: Mapping[str, Any]) -> AgentAnswer | Clarification:
    """The answer, or the clarification the graph paused on."""
    interrupts = values.get("__interrupt__")
    if interrupts:
        return Clarification(**interrupts[0].value)
    return AgentAnswer.from_state(values)


async def ask(
    graph: CompiledStateGraph,
    question: str,
    *,
    context: AgentContext,
    thread_id: str,
    scope: str | None = None,
    evidence: str | None = None,
) -> AgentAnswer | Clarification:
    """Answer one question; thread_id keeps the conversation when the graph has a checkpointer."""
    values = await graph.ainvoke(
        {"question": question, "scope": scope, "evidence": evidence},
        {"configurable": {"thread_id": thread_id}},
        context=context,
    )
    return _outcome(values)


async def answer_clarification(
    graph: CompiledStateGraph, choice: str, *, context: AgentContext, thread_id: str
) -> AgentAnswer | Clarification:
    """Resume the paused question of thread_id with the user's choice."""
    values = await graph.ainvoke(
        Command(resume=choice), {"configurable": {"thread_id": thread_id}}, context=context
    )
    return _outcome(values)


class StepDone(BaseModel):
    """A step of the graph has ended, `seconds` after the one before it."""

    step: str
    seconds: float


async def stream_question(
    graph: CompiledStateGraph,
    payload: Mapping[str, Any] | Command,
    *,
    context: AgentContext,
    thread_id: str,
) -> AsyncIterator[StepDone | AgentAnswer | Clarification]:
    """Run the graph until it ends or pauses: a StepDone for each step, then the answer or
    the clarification. The payload is a new question ({"question": ...}) or the user's choice
    (Command(resume=choice)); the graph needs a checkpointer."""
    config = {"configurable": {"thread_id": thread_id}}
    paused: Clarification | None = None
    last = time.perf_counter()
    async for update in graph.astream(payload, config, context=context, stream_mode="updates"):
        for step, change in update.items():
            if step == "__interrupt__":
                paused = Clarification(**change[0].value)
                continue
            now = time.perf_counter()
            yield StepDone(step=step, seconds=round(now - last, 3))
            last = now
    if paused is not None:
        yield paused
        return
    state = await graph.aget_state(config)
    yield AgentAnswer.from_state(state.values)
