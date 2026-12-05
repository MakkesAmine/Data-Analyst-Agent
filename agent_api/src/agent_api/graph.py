"""The agent's graph: one graph for the three modes, the routing reads the mode.

Benchmark path: start → choose_tables → explore (if on) → write_sql → verify → execute →
finish. After a refused query, an SQL error or an empty result, the graph goes back to
write_sql, 2 times at most; then it gives up honestly with its last query and the error.
"""

from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from agent_api import nodes
from agent_api.state import AgentAnswer, AgentContext, AgentState, Clarification

__all__ = ["AgentContext", "ask", "build_graph"]


def build_graph(*, checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    graph = StateGraph(AgentState, context_schema=AgentContext)
    for step in (
        nodes.start,
        nodes.choose_tables,
        nodes.explore,
        nodes.write_sql,
        nodes.verify,
        nodes.execute,
        nodes.finish,
    ):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "start")
    graph.add_edge("start", "choose_tables")
    graph.add_conditional_edges(
        "choose_tables", nodes.after_choose_tables, ["explore", "write_sql"]
    )
    graph.add_edge("explore", "write_sql")
    graph.add_edge("write_sql", "verify")
    graph.add_conditional_edges("verify", nodes.after_verify, ["execute", "write_sql", "finish"])
    graph.add_conditional_edges("execute", nodes.after_execute, ["finish", "write_sql"])
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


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
    return AgentAnswer.from_state(values)
