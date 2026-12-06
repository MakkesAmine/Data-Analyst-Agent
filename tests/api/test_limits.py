"""The free questions of the public demo: a few per visitor and per day, and a cap for all."""

from datetime import date

import httpx
import pytest
from support.api_client import (
    AFTER_TABLES,
    AMBIGUOUS,
    CHOICES,
    TABLES,
    events,
    make_settings,
    running,
    understood,
)
from support.fake_model import ScriptedModel

from agent_api.limits import DAILY_CAP_REACHED, VISITOR_LIMIT_REACHED, DemoLimits, LimitReached

OFF_TOPIC = understood("off_topic", language="en", restated="Will it rain?")


class Clock:
    def __init__(self) -> None:
        self.day = date(2026, 12, 5)

    def __call__(self) -> date:
        return self.day


def test_three_questions_per_visitor_then_none_until_the_next_day():
    clock = Clock()
    limits = DemoLimits(per_visitor=3, daily_cap=100, today=clock)
    assert [limits.take("1.2.3.4") for _ in range(3)] == [2, 1, 0]
    with pytest.raises(LimitReached) as refused:
        limits.take("1.2.3.4")
    assert str(refused.value) == VISITOR_LIMIT_REACHED.format(limit=3)
    assert limits.take("5.6.7.8") == 2  # another visitor
    clock.day = date(2026, 12, 6)
    assert limits.remaining("1.2.3.4") == 3
    assert limits.take("1.2.3.4") == 2


def test_the_daily_cap_counts_every_visitor():
    clock = Clock()
    limits = DemoLimits(per_visitor=3, daily_cap=4, today=clock)
    for visitor in ["a", "a", "b", "c"]:
        limits.take(visitor)
    with pytest.raises(LimitReached) as refused:
        limits.take("d")
    assert str(refused.value) == DAILY_CAP_REACHED
    assert limits.remaining("d") == 0
    clock.day = date(2026, 12, 6)
    assert limits.take("d") == 2


def test_a_refused_question_is_not_counted():
    limits = DemoLimits(per_visitor=1, daily_cap=3, today=Clock())
    limits.take("a")
    for _ in range(3):
        with pytest.raises(LimitReached):
            limits.take("a")
    assert limits.take("b") == 0
    assert limits.take("c") == 0  # the refusals of a did not use the daily cap


@pytest.mark.db
async def test_the_api_refuses_a_fourth_question_and_tells_what_remains(ro_pool):
    settings = make_settings(demo_limits=True, demo_per_visitor=3, demo_daily_cap=60)
    async with running(ro_pool, ScriptedModel(answers=[OFF_TOPIC] * 3), settings) as (client, _):
        before = (await client.get("/api/quota")).json()
        starts = [events(await client.post("/api/ask", json={"question": "Rain?"}))[0][1]]
        for _ in range(2):
            starts.append(events(await client.post("/api/ask", json={"question": "Rain?"}))[0][1])
        refused = await client.post("/api/ask", json={"question": "Rain?"})
        after = (await client.get("/api/quota")).json()
    assert before == {"remaining": 3, "limit": 3}
    assert [start["remaining"] for start in starts] == [2, 1, 0]
    assert refused.status_code == 429
    assert refused.json() == {"detail": VISITOR_LIMIT_REACHED.format(limit=3)}
    assert after == {"remaining": 0, "limit": 3}


@pytest.mark.db
async def test_answering_a_clarification_is_free(ro_pool):
    settings = make_settings(demo_limits=True, demo_per_visitor=1, demo_daily_cap=60)
    model = ScriptedModel(answers=[AMBIGUOUS, TABLES, *AFTER_TABLES])
    async with running(ro_pool, model, settings) as (client, _):
        paused = events(await client.post("/api/ask", json={"question": "Les meilleurs ?"}))
        body = {"thread_id": paused[0][1]["thread_id"], "choice": CHOICES[0]}
        resumed = events(await client.post("/api/clarify", json=body))
    assert paused[0][1]["remaining"] == 0
    assert resumed[0][1]["remaining"] == 0
    assert resumed[-1][0] == "answer"


@pytest.mark.db
async def test_each_address_has_its_own_questions(ro_pool):
    settings = make_settings(demo_limits=True, demo_per_visitor=1, demo_daily_cap=60)
    model = ScriptedModel(answers=[OFF_TOPIC] * 2)
    async with running(ro_pool, model, settings) as (client, app):
        first = await client.post("/api/ask", json={"question": "Rain?"})
        transport = httpx.ASGITransport(app=app, client=("203.0.113.9", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://api.test") as other:
            second = await other.post("/api/ask", json={"question": "Rain?"})
    assert (first.status_code, second.status_code) == (200, 200)


VISITOR = "X-Visitor-Id"


@pytest.mark.db
async def test_each_browser_has_its_own_questions_even_behind_one_address(ro_pool):
    settings = make_settings(demo_limits=True, demo_per_visitor=1, demo_daily_cap=60)
    model = ScriptedModel(answers=[OFF_TOPIC] * 2)
    async with running(ro_pool, model, settings) as (client, _):
        mine, other = {VISITOR: "browser-aaaaaaaa"}, {VISITOR: "browser-bbbbbbbb"}
        first = await client.post("/api/ask", json={"question": "Rain?"}, headers=mine)
        again = await client.post("/api/ask", json={"question": "Rain?"}, headers=mine)
        second = await client.post("/api/ask", json={"question": "Rain?"}, headers=other)
        left = {
            name: (await client.get("/api/quota", headers={VISITOR: visitor})).json()["remaining"]
            for name, visitor in [
                ("mine", "browser-aaaaaaaa"),
                ("other", "browser-bbbbbbbb"),
                ("newcomer", "browser-cccccccc"),
            ]
        }
    assert (first.status_code, again.status_code, second.status_code) == (200, 429, 200)
    assert left == {"mine": 0, "other": 0, "newcomer": 1}


@pytest.mark.parametrize("sent", ["", "short", "has spaces in it!", "x" * 65])
@pytest.mark.db
async def test_an_unusable_id_counts_for_the_address(ro_pool, sent):
    settings = make_settings(demo_limits=True, demo_per_visitor=1, demo_daily_cap=60)
    async with running(ro_pool, ScriptedModel(answers=[OFF_TOPIC]), settings) as (client, _):
        asked = await client.post("/api/ask", json={"question": "Rain?"}, headers={VISITOR: sent})
        without_id = (await client.get("/api/quota")).json()
    assert asked.status_code == 200
    assert without_id["remaining"] == 0  # the question was counted for the address


@pytest.mark.db
async def test_without_demo_limits_nothing_is_counted(ro_pool):
    async with running(ro_pool, ScriptedModel(answers=[OFF_TOPIC])) as (client, _):
        quota = (await client.get("/api/quota")).json()
        start = events(await client.post("/api/ask", json={"question": "Rain?"}))[0][1]
    assert quota == {"remaining": None, "limit": None}
    assert start["remaining"] is None
