"""The API running in the test's own event loop, with a ScriptedModel and the real MCP server
connected in memory to the synthetic mini Olist (mcp_test).

httpx's ASGI transport keeps the whole response before returning it: a test reads the events
once the stream has ended.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from psycopg_pool import ConnectionPool

from agent_api.api import create_app
from agent_api.api_settings import ApiSettings
from support.mcp_memory import in_memory_database

ORIGIN = "http://localhost:3000"
MCP_TEST_DB = "mcp_test"


def make_settings(**changes: Any) -> ApiSettings:
    """Settings that ignore the project's .env file."""
    values = {"agent_database": MCP_TEST_DB, "web_origins": [ORIGIN], **changes}
    return ApiSettings(_env_file=None, **values)


@asynccontextmanager
async def running(
    pool: ConnectionPool, model: BaseChatModel, settings: ApiSettings | None = None
) -> AsyncIterator[tuple[httpx.AsyncClient, FastAPI]]:
    """The app started (its lifespan opens the MCP session in this task) and a client."""
    app = create_app(
        settings or make_settings(), models=[model], open_db=lambda: in_memory_database(pool)
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://api.test") as client:
            yield client, app


def events(response: httpx.Response) -> list[tuple[str, Any]]:
    """The (event, data) pairs of a text/event-stream response; comments are skipped."""
    found = []
    for block in response.text.replace("\r\n", "\n").split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if line and not line.startswith(":")
        )
        if "data" in fields:
            found.append((fields.get("event", "message"), json.loads(fields["data"])))
    return found


# The model's answers for one question: the number of customers per state.
QUESTION = "Combien de clients par État ?"
STATES_SQL = (
    "SELECT customer_state, count(*) AS customers FROM customers GROUP BY 1 ORDER BY 2 DESC"
)
TABLES = '{"tables": ["customers"]}'
BAR = '{"kind": "bar", "x": "customer_state", "y": "customers"}'
EXPLANATION = "SP compte 2 clients, et RJ en compte 1."
CHOICES = ["par nombre de clients", "par nombre de commandes"]
STEPS = [
    "start",
    "understand",
    "choose_tables",
    "explore",
    "write_sql",
    "verify",
    "execute",
    "choose_chart",
    "explain",
    "finish",
]


def understood(kind="clear", language="fr", restated=QUESTION, **extra):
    return json.dumps(
        {
            "kind": kind,
            "language": language,
            "restated": restated,
            "clarification": extra.get("clarification"),
            "choices": extra.get("choices", []),
        },
        ensure_ascii=False,
    )


AMBIGUOUS = understood("ambiguous", clarification="Selon quoi ?", choices=CHOICES)
AFTER_TABLES = ["done", STATES_SQL, BAR, EXPLANATION]  # "done": no data to explore
ANSWERED = [understood(), TABLES, *AFTER_TABLES]
