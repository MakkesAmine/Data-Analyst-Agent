"""What the graph keeps while it answers a question, and what it gives back."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, Field

from agent_api.charts import Chart
from agent_api.database import Database
from agent_api.structured import RunStats

Mode = Literal["full", "bench", "demo"]
Language = Literal["fr", "en"]
Status = Literal["answered", "off_topic", "failed"]

HISTORY_TURNS = 3


@dataclass
class AgentContext:
    """What a run needs besides the question; passed to LangGraph with context=."""

    models: Sequence[BaseChatModel]  # in the order they are tried
    db: Database
    mode: Mode = "full"
    explore: bool = True


class Turn(BaseModel):
    """An answered question of the conversation, shown to the model for a follow-up."""

    question: str
    sql: str


class AgentState(TypedDict, total=False):
    """Plain JSON values only: the checkpointer stores the state between two questions."""

    # Given by ask() with each question.
    question: str
    scope: str | None
    evidence: str | None
    # Kept from one question to the next: the last answered turns (Turn as dicts).
    history: list[dict[str, Any]]
    # Reset by the start node for each question.
    mode: Mode
    explore: bool
    language: Language | None
    restated: str | None
    catalog: list[dict[str, Any]]  # the tables list_tables gave, read once per question
    clarification: dict[str, Any] | None  # a Clarification waiting for the user's choice
    tables: list[str]
    schema: str
    notes: list[str]
    sql: str | None
    previous_sql: str | None  # the attempt before a correction
    error: str | None  # what went wrong with the last attempt
    result: dict[str, Any] | None  # columns, rows, row_count, truncated
    status: Status | None
    chart: dict[str, Any] | None
    explanation: str | None
    stats: dict[str, int]  # RunStats


class AgentAnswer(BaseModel):
    status: Status
    question: str
    language: Language | None = None
    tables: list[str] = Field(default_factory=list)
    sql: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)  # 1000 at most
    row_count: int = 0
    truncated: bool = False
    chart: Chart | None = None
    explanation: str | None = None
    error: str | None = None
    stats: RunStats = Field(default_factory=RunStats)

    @classmethod
    def from_state(cls, state: Mapping[str, Any]) -> AgentAnswer:
        result = state.get("result") or {}
        return cls(
            status=state["status"],
            question=state["question"],
            language=state.get("language"),
            tables=state.get("tables", []),
            sql=state.get("sql"),
            columns=result.get("columns", []),
            rows=result.get("rows", []),
            row_count=result.get("row_count", 0),
            truncated=result.get("truncated", False),
            chart=state.get("chart"),
            explanation=state.get("explanation"),
            error=state.get("error"),
            stats=RunStats(**state.get("stats", {})),
        )


class Clarification(BaseModel):
    """The agent asks which meaning the question has, before going on."""

    question: str
    choices: list[str] = Field(min_length=2, max_length=3)
