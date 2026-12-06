"""Tests for the HTTP API: the agent's work streamed as server-sent events.

A ScriptedModel answers in place of the real model; the real MCP server reads the synthetic
mini Olist (mcp_test) in memory. See support/api_client.py.
"""

import asyncio
from typing import Any

import pytest
from langchain_core.outputs import ChatResult
from pydantic import Field, SkipValidation
from support.api_client import (
    AFTER_TABLES,
    AMBIGUOUS,
    ANSWERED,
    CHOICES,
    EXPLANATION,
    ORIGIN,
    QUESTION,
    STEPS,
    TABLES,
    events,
    running,
    understood,
)
from support.fake_model import ScriptedModel
from support.rate_limits import DAY, MINUTE, rate_limit

from agent_api.api import BUSY, EXPIRED, FAILED, QUESTION_MAX_CHARS, RATE_LIMITED


def ask(client, question=QUESTION, **body: Any):
    return client.post("/api/ask", json={"question": question, **body})


class GatedModel(ScriptedModel):
    """Waits for `gate` before each answer, so that a question stays in progress."""

    entered: SkipValidation[asyncio.Event] = Field(default_factory=asyncio.Event)
    gate: SkipValidation[asyncio.Event] = Field(default_factory=asyncio.Event)

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.entered.set()
        await self.gate.wait()
        return self._generate(messages, stop, run_manager, **kwargs)


@pytest.mark.db
async def test_health_and_schema(ro_pool):
    async with running(ro_pool, ScriptedModel(answers=[])) as (client, _):
        health = await client.get("/api/health")
        schema = await client.get("/api/schema")
    assert (health.status_code, health.json()) == (200, {"status": "ok"})
    assert schema.json()["database"] == "mcp_test"
    tables = {table["name"]: table for table in schema.json()["tables"]}
    assert {"customers", "orders", "order_items", "sellers"} <= tables.keys()
    columns = {column["name"]: column for column in tables["customers"]["columns"]}
    assert columns["customer_state"]["type"] == "character(2)"
    assert columns["customer_id"]["primary_key"] is True
    assert tables["orders"]["description"]  # the descriptions written in phase 2
    assert isinstance(tables["orders"]["row_estimate"], int)


@pytest.mark.db
async def test_ask_streams_each_step_then_the_answer(ro_pool):
    async with running(ro_pool, ScriptedModel(answers=ANSWERED)) as (client, _):
        response = await ask(client)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    found = events(response)
    (first, start), *steps, (last, answer) = found
    assert first == "start"
    assert len(start["thread_id"]) >= 16
    assert start["remaining"] is None
    assert [name for name, _ in steps] == ["step"] * len(STEPS)
    assert [data["step"] for _, data in steps] == STEPS
    assert last == "answer"
    assert answer["status"] == "answered"
    assert answer["rows"] == [["SP", 2], ["RJ", 1]]
    assert answer["chart"]["spec"]["mark"] == "bar"
    # Each figure of the explanation points to the cell it comes from.
    figures = [(f["text"], f["row"], f["column"]) for f in answer["figures"]]
    assert figures == [("2", 0, 1), ("1", 1, 1)]
    assert EXPLANATION[answer["figures"][0]["start"] : answer["figures"][0]["end"]] == "2"


@pytest.mark.db
async def test_a_clarification_then_the_choice_in_the_same_conversation(ro_pool):
    model = ScriptedModel(answers=[AMBIGUOUS, TABLES, *AFTER_TABLES])
    async with running(ro_pool, model) as (client, _):
        paused = events(await ask(client, "Les meilleurs États ?"))
        thread_id = paused[0][1]["thread_id"]
        body = {"thread_id": thread_id, "choice": CHOICES[0]}
        resumed = events(await client.post("/api/clarify", json=body))
    assert paused[-1] == ("clarification", {"question": "Selon quoi ?", "choices": CHOICES})
    assert "answer" not in [name for name, _ in paused]
    assert resumed[0] == ("start", {"thread_id": thread_id, "remaining": None})
    assert resumed[1] == ("step", {"step": "clarify", "seconds": resumed[1][1]["seconds"]})
    assert resumed[-1][0] == "answer"
    assert resumed[-1][1]["status"] == "answered"


@pytest.mark.db
async def test_a_follow_up_question_sees_the_conversation(ro_pool):
    count = "SELECT count(*) AS n FROM orders"
    first = [understood(restated="Combien de commandes ?"), '{"tables": ["orders"]}', "done"]
    first += [count, '{"kind": "number", "y": "n"}', "Il y a 3 commandes."]
    model = ScriptedModel(answers=[*first, *ANSWERED])
    async with running(ro_pool, model) as (client, _):
        before = events(await ask(client, "Combien de commandes ?"))
        thread_id = before[0][1]["thread_id"]
        after = events(await ask(client, "Et de clients par État ?", thread_id=thread_id))
    assert after[0][1]["thread_id"] == thread_id
    assert after[-1][1]["status"] == "answered"
    understand_prompt = model.calls[6][-1].content  # call 7: understand the follow-up
    assert f"Question: Combien de commandes ?\nSQL: {count}" in understand_prompt


@pytest.mark.db
async def test_choosing_in_an_unknown_conversation_says_it_expired(ro_pool):
    async with running(ro_pool, ScriptedModel(answers=[])) as (client, _):
        body = {"thread_id": "unknown-thread", "choice": CHOICES[0]}
        response = await client.post("/api/clarify", json=body)
    assert (response.status_code, response.json()) == (404, {"detail": EXPIRED})


@pytest.mark.db
async def test_choosing_when_no_choice_is_waiting_says_it_expired(ro_pool):
    async with running(ro_pool, ScriptedModel(answers=ANSWERED)) as (client, _):
        thread_id = events(await ask(client))[0][1]["thread_id"]
        body = {"thread_id": thread_id, "choice": CHOICES[0]}
        response = await client.post("/api/clarify", json=body)
    assert (response.status_code, response.json()) == (404, {"detail": EXPIRED})


@pytest.mark.db
async def test_a_model_failure_streams_an_error_without_its_details(ro_pool):
    hidden = "connection reset by 10.1.2.3 (key gsk_not_for_the_browser)"
    model = ScriptedModel(answers=[RuntimeError(hidden)])
    async with running(ro_pool, model) as (client, _):
        failed = await ask(client, thread_id="broken")
        # The conversation is free again: the next question is accepted (and fails too, the
        # model has no answer left).
        again = await ask(client, thread_id="broken")
    assert events(failed)[-1] == ("error", {"message": FAILED})
    assert "gsk_" not in failed.text and "10.1.2.3" not in failed.text
    assert "Traceback" not in failed.text
    assert again.status_code == 200


@pytest.mark.db
@pytest.mark.parametrize(("limit", "kind"), [(MINUTE, "minute"), (DAY, "day")])
async def test_a_rate_limit_says_when_to_come_back(ro_pool, limit, kind):
    async with running(ro_pool, ScriptedModel(answers=[rate_limit(limit)])) as (client, _):
        response = await ask(client)
    assert events(response)[-1] == ("error", {"message": RATE_LIMITED[kind]})


@pytest.mark.db
@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": "   "},
        {"question": "x" * (QUESTION_MAX_CHARS + 1)},
        {"question": QUESTION, "thread_id": "../../etc"},
        {},
    ],
)
async def test_an_invalid_question_is_refused(ro_pool, body):
    async with running(ro_pool, ScriptedModel(answers=[])) as (client, _):
        response = await client.post("/api/ask", json=body)
    assert response.status_code == 422


@pytest.mark.db
async def test_a_second_question_while_the_first_runs_is_refused(ro_pool):
    model = GatedModel(answers=ANSWERED)
    async with running(ro_pool, model) as (client, _):
        first = asyncio.create_task(ask(client, thread_id="busy"))
        try:
            await asyncio.wait_for(model.entered.wait(), timeout=10)
            # Bounded: if the second question were accepted, it would wait at the gate too.
            second = await asyncio.wait_for(ask(client, thread_id="busy"), timeout=10)
        finally:
            model.gate.set()
        answered = await asyncio.wait_for(first, timeout=10)
    assert (second.status_code, second.json()) == (409, {"detail": BUSY})
    assert events(answered)[-1][0] == "answer"


def preflight(origin: str) -> dict[str, str]:
    return {
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    }


@pytest.mark.db
async def test_the_web_interface_may_send_its_visitor_id(ro_pool):
    headers = {
        **preflight(ORIGIN),
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "x-visitor-id",
    }
    async with running(ro_pool, ScriptedModel(answers=[])) as (client, _):
        allowed = await client.options("/api/quota", headers=headers)
    assert allowed.status_code == 200
    assert "x-visitor-id" in allowed.headers["access-control-allow-headers"].lower()


@pytest.mark.db
async def test_only_the_web_interface_may_call_the_api(ro_pool):
    async with running(ro_pool, ScriptedModel(answers=[])) as (client, _):
        allowed = await client.options("/api/ask", headers=preflight(ORIGIN))
        refused = await client.options("/api/ask", headers=preflight("https://elsewhere.example"))
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    assert refused.status_code == 400
    assert "access-control-allow-origin" not in refused.headers
