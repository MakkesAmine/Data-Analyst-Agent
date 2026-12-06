"""The HTTP API: the agent's work, streamed step by step as server-sent events.

  uv run uvicorn agent_api.api:make_app --factory --port 8000

POST /api/ask asks a question; POST /api/clarify gives the choice the agent asked for. Both
stream the same events: `start` (the conversation's id), one `step` per step of the graph,
then `clarification`, `answer` or `error`. The browser reads the stream with fetch():
EventSource only sends GET requests.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from collections.abc import AsyncIterable, AsyncIterator, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, NamedTuple

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langchain_core.language_models import BaseChatModel
from langchain_mcp_adapters.sessions import Connection
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from pydantic import BaseModel, StringConstraints

from agent_api.api_settings import ApiSettings
from agent_api.database import Database, http_connection, open_database
from agent_api.dataset import QUESTION_MAX_CHARS, load_dataset
from agent_api.examples import answer_data, load_examples
from agent_api.graph import AgentContext, StepDone, build_graph, stream_question
from agent_api.limits import DemoLimits, LimitReached
from agent_api.llm import rate_limit_kind
from agent_api.state import AgentAnswer, Clarification

logger = logging.getLogger(__name__)

CHOICE_MAX_CHARS = 200
BUSY = "A question is still running in this conversation: wait for its answer."
EXPIRED = "This conversation has expired: ask your question again."
FAILED = "The agent could not answer this question. Try again."
RATE_LIMITED = {
    "minute": "The model has reached its limit for this minute. Try again in a minute.",
    "day": "The model has reached its limit for today. Try again tomorrow.",
}

type ThreadId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
type OpenDatabase = Callable[[], AbstractAsyncContextManager[Database]]


class AskRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=QUESTION_MAX_CHARS)
    ]
    thread_id: ThreadId | None = None  # None starts a new conversation


class ClarifyRequest(BaseModel):
    thread_id: ThreadId
    choice: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=CHOICE_MAX_CHARS)
    ]


class Run(NamedTuple):
    """What to give the graph, and in which conversation."""

    thread_id: str
    payload: Mapping[str, Any] | Command
    remaining: int | None  # free questions left today, None without limits


def public_message(error: BaseException) -> str:
    """What the browser is told: never the error itself, which may hold internal details."""
    kind = rate_limit_kind(error)
    return RATE_LIMITED[kind] if kind else FAILED


def _event(item: StepDone | AgentAnswer | Clarification) -> ServerSentEvent:
    if isinstance(item, StepDone):
        return ServerSentEvent(event="step", data=item.model_dump())
    if isinstance(item, Clarification):
        return ServerSentEvent(event="clarification", data=item.model_dump())
    return ServerSentEvent(event="answer", data=answer_data(item))


@dataclass
class Agent:
    """What the routes share: the graph, what it runs with, and the busy conversations."""

    graph: CompiledStateGraph
    context: AgentContext
    schema: dict[str, Any]
    examples: list[dict[str, Any]]
    limits: DemoLimits | None = None
    busy: set[str] = field(default_factory=set)

    @asynccontextmanager
    async def occupy(self, thread_id: str) -> AsyncIterator[None]:
        """One question at a time in a conversation: two would write over the same state."""
        if thread_id in self.busy:
            raise HTTPException(409, BUSY)
        self.busy.add(thread_id)
        try:
            yield
        finally:
            self.busy.discard(thread_id)

    async def waiting_for_choice(self, thread_id: str) -> bool:
        state = await self.graph.aget_state({"configurable": {"thread_id": thread_id}})
        return any(task.interrupts for task in state.tasks)

    def remaining(self, visitor: str) -> int | None:
        return None if self.limits is None else self.limits.remaining(visitor)

    def take(self, visitor: str) -> int | None:
        """Counts one free question of the visitor; 429 when none is left."""
        if self.limits is None:
            return None
        try:
            return self.limits.take(visitor)
        except LimitReached as refused:
            raise HTTPException(429, str(refused)) from None

    async def events(self, run: Run) -> AsyncIterator[ServerSentEvent]:
        start = {"thread_id": run.thread_id, "remaining": run.remaining}
        yield ServerSentEvent(event="start", data=start)
        try:
            stream = stream_question(
                self.graph, run.payload, context=self.context, thread_id=run.thread_id
            )
            async for item in stream:
                yield _event(item)
        except Exception as error:
            logger.exception("the question failed in conversation %s", run.thread_id)
            yield ServerSentEvent(event="error", data={"message": public_message(error)})


def get_agent(request: Request) -> Agent:
    return request.app.state.agent


VISITOR_HEADER = "X-Visitor-Id"
VISITOR_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


def get_visitor(request: Request) -> str:
    """Who is asking, for the free questions: the id the browser keeps, else its address.

    Behind a host's proxy every request can reach the API from the proxy's address, so an
    address alone would give all visitors one shared count. The browser therefore sends a random
    id of its own (web/lib/visitor.ts). A request without a usable id (a script, an old page)
    is counted for its address.
    """
    sent = request.headers.get(VISITOR_HEADER, "")
    if VISITOR_ID.fullmatch(sent):
        return f"id:{sent}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


type AgentDep = Annotated[Agent, Depends(get_agent)]
type VisitorDep = Annotated[str, Depends(get_visitor)]


async def question_run(
    body: AskRequest, agent: AgentDep, visitor: VisitorDep
) -> AsyncIterator[Run]:
    """Holds the conversation until the stream has ended (FastAPI closes the dependency then)."""
    thread_id = body.thread_id or uuid.uuid4().hex
    async with agent.occupy(thread_id):
        remaining = agent.take(visitor)  # after occupy: a refused question costs nothing
        payload = {"question": body.question, "scope": None, "evidence": None}
        yield Run(thread_id, payload, remaining)


async def choice_run(
    body: ClarifyRequest, agent: AgentDep, visitor: VisitorDep
) -> AsyncIterator[Run]:
    """The choice continues a question already counted: it is free."""
    async with agent.occupy(body.thread_id):
        if not await agent.waiting_for_choice(body.thread_id):
            raise HTTPException(404, EXPIRED)
        yield Run(body.thread_id, Command(resume=body.choice), agent.remaining(visitor))


router = APIRouter(prefix="/api")


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/schema")
async def schema(agent: AgentDep) -> dict[str, Any]:
    return agent.schema


@router.get("/examples")
async def examples(agent: AgentDep) -> list[dict[str, Any]]:
    return agent.examples


@router.get("/quota")
async def quota(agent: AgentDep, visitor: VisitorDep) -> dict[str, int | None]:
    limit = None if agent.limits is None else agent.limits.per_visitor
    return {"remaining": agent.remaining(visitor), "limit": limit}


@router.post("/ask", response_class=EventSourceResponse)
async def ask_question(
    run: Annotated[Run, Depends(question_run)], agent: AgentDep
) -> AsyncIterable[ServerSentEvent]:
    async for event in agent.events(run):
        yield event


@router.post("/clarify", response_class=EventSourceResponse)
async def clarify(
    run: Annotated[Run, Depends(choice_run)], agent: AgentDep
) -> AsyncIterable[ServerSentEvent]:
    async for event in agent.events(run):
        yield event


async def read_schema(db: Database, database: str) -> dict[str, Any]:
    """The tables and their columns, for the interface; read once, when the API starts."""
    tables = await db.list_tables()
    rows = {table["name"]: table["row_estimate"] for table in tables}
    described = await db.describe(list(rows))
    return {
        "database": database,
        "tables": [{**table, "row_estimate": rows[table["name"]]} for table in described],
    }


@asynccontextmanager
async def open_checkpointer(dsn: str) -> AsyncIterator[BaseCheckpointSaver]:
    if not dsn:
        yield InMemorySaver()
        return
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
        await saver.setup()
        yield saver


def create_app(
    settings: ApiSettings, *, models: Sequence[BaseChatModel], open_db: OpenDatabase
) -> FastAPI:
    dataset = load_dataset(settings.dataset_file, settings.agent_database)  # a mistake stops here

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            db = await stack.enter_async_context(open_db())
            dsn = settings.checkpoint_dsn.get_secret_value()
            checkpointer = await stack.enter_async_context(open_checkpointer(dsn))
            context = AgentContext(
                models=models, db=db, mode=settings.agent_mode, explore=settings.agent_explore
            )
            limits = None
            if settings.demo_limits:
                limits = DemoLimits(
                    per_visitor=settings.demo_per_visitor, daily_cap=settings.demo_daily_cap
                )
            app.state.agent = Agent(
                graph=build_graph(checkpointer=checkpointer),
                context=context,
                schema={
                    **await read_schema(db, settings.agent_database),
                    "dataset": dataset.public(),
                },
                examples=load_examples(settings.examples_file),
                limits=limits,
            )
            yield

    app = FastAPI(title="Data analyst agent", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.web_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", VISITOR_HEADER],
    )
    app.include_router(router)
    return app


def mcp_connection(settings: ApiSettings) -> Connection:
    """The MCP server: started by the API over stdio, or reached over HTTP (docker compose)."""
    if settings.agent_mcp_url:
        return http_connection(settings.agent_mcp_url)
    from agent_api.cli import server_connection

    return server_connection(settings.agent_database)


def make_app() -> FastAPI:
    """The app uvicorn serves: the models named in .env, the MCP server started over stdio."""
    from dotenv import load_dotenv

    from agent_api.cli import model_specs
    from agent_api.llm import build_models
    from mcp_server.config import PROJECT_ROOT

    load_dotenv(PROJECT_ROOT / ".env")
    settings = ApiSettings()
    specs = model_specs(settings.agent_mode, None, os.environ)
    models = build_models(specs[0], specs[1:])

    def open_db() -> AbstractAsyncContextManager[Database]:
        return open_database(mcp_connection(settings))

    return create_app(settings, models=models, open_db=open_db)
