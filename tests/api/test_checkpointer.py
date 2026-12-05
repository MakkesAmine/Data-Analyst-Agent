"""The PostgreSQL checkpointer keeps a conversation when the API restarts.

The test is synchronous and runs its own SelectorEventLoop: psycopg's async mode cannot use
the ProactorEventLoop that Windows uses by default (Linux uses a selector loop anyway).
"""

import asyncio

import psycopg
import pytest
from psycopg import sql
from support.api_client import (
    AFTER_TABLES,
    AMBIGUOUS,
    CHOICES,
    TABLES,
    events,
    make_settings,
    running,
)
from support.fake_model import ScriptedModel

from loaders.settings import admin_dsn

CHECKPOINT_TEST_DB = "checkpoint_test"


def _recreate(name: str, *, create: bool) -> None:
    with psycopg.connect(admin_dsn("postgres"), autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )
        if create:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture
def checkpoint_dsn(require_db):
    _recreate(CHECKPOINT_TEST_DB, create=True)
    yield admin_dsn(CHECKPOINT_TEST_DB)
    _recreate(CHECKPOINT_TEST_DB, create=False)


async def _ask_then_restart_then_choose(pool, dsn: str):
    settings = make_settings(checkpoint_dsn=dsn)
    async with running(pool, ScriptedModel(answers=[AMBIGUOUS]), settings) as (client, _):
        paused = events(await client.post("/api/ask", json={"question": "Les meilleurs États ?"}))
    thread_id = paused[0][1]["thread_id"]
    model = ScriptedModel(answers=[TABLES, *AFTER_TABLES])
    async with running(pool, model, settings) as (client, _):
        body = {"thread_id": thread_id, "choice": CHOICES[0]}
        resumed = events(await client.post("/api/clarify", json=body))
    return paused, resumed


@pytest.mark.db
def test_a_clarification_survives_a_restart(ro_pool, checkpoint_dsn):
    scenario = _ask_then_restart_then_choose(ro_pool, checkpoint_dsn)
    paused, resumed = asyncio.run(scenario, loop_factory=asyncio.SelectorEventLoop)
    assert paused[-1][0] == "clarification"
    assert resumed[1][1]["step"] == "clarify"
    assert resumed[-1][0] == "answer"
    assert resumed[-1][1]["status"] == "answered"
