"""Tests for the evaluation runner, on the synthetic mini Olist (mcp_test).

The agent talks to the real MCP server connected in memory, and a ScriptedModel gives its
answers; Groq's rate limits are raised by the model (support/rate_limits.py).
"""

import json

import psycopg
import pytest
from support.fake_model import ScriptedModel
from support.mcp_memory import in_memory_database
from support.rate_limits import DAY, MINUTE, rate_limit

from evaluation.questions import BirdQuestion
from evaluation.run import (
    MAX_WAITS,
    AnswerLine,
    drop_errors,
    rate_limit_kind,
    read_lines,
    results_path,
    run_questions,
)
from loaders.settings import readonly_dsn

ORDERS = BirdQuestion(
    question_id=1,
    db_id="olist",
    question="How many orders?",
    SQL="SELECT count(*) FROM orders",
    difficulty="simple",
)
STATES = BirdQuestion(
    question_id=2,
    db_id="olist",
    question="How many customers per state?",
    SQL="SELECT customer_state, count(*) FROM customers GROUP BY 1",
    difficulty="moderate",
)
ORDERS_ANSWERS = ['{"tables": ["orders"]}', "SELECT count(*) AS n FROM orders"]
STATES_ANSWERS = [
    '{"tables": ["customers"]}',
    "SELECT customer_state, count(*) FROM customers GROUP BY 1",
]


async def run(pool, mcp_db, questions, answers, out_path, *, config="agent-noexplore", waits=None):
    model = ScriptedModel(answers=answers)

    async def fake_sleep(seconds):
        waits.append(seconds)

    async with in_memory_database(pool) as db:
        with psycopg.connect(readonly_dsn(mcp_db), autocommit=True) as conn:
            summary = await run_questions(
                questions,
                config=config,
                model_name="scripted",
                models=[model],
                db=db,
                conn=conn,
                out_path=out_path,
                sleep=fake_sleep,
            )
    return summary, model


@pytest.mark.db
async def test_one_line_per_question(ro_pool, mcp_db, tmp_path):
    out = tmp_path / "answers.jsonl"
    summary, _ = await run(ro_pool, mcp_db, [ORDERS, STATES], ORDERS_ANSWERS + STATES_ANSWERS, out)
    lines = read_lines(out)
    assert (summary.asked, summary.skipped, summary.stopped) == (2, 0, None)
    assert [(line.question_id, line.ex, line.status) for line in lines] == [
        (1, 1, "answered"),
        (2, 1, "answered"),
    ]
    first = lines[0]
    assert first.sql == "SELECT count(*) AS n FROM orders"
    assert (first.config, first.model, first.difficulty) == (
        "agent-noexplore",
        "scripted",
        "simple",
    )
    assert first.stats.llm_calls == 2
    assert first.seconds > 0


@pytest.mark.db
async def test_resume_skips_written_questions(ro_pool, mcp_db, tmp_path):
    out = tmp_path / "answers.jsonl"
    await run(ro_pool, mcp_db, [ORDERS], ORDERS_ANSWERS, out)
    summary, model = await run(ro_pool, mcp_db, [ORDERS, STATES], STATES_ANSWERS, out)
    assert (summary.asked, summary.skipped) == (1, 1)
    assert [line.question_id for line in read_lines(out)] == [1, 2]
    assert len(model.calls) == 2


@pytest.mark.db
async def test_minute_limit_waits_then_asks_again(ro_pool, mcp_db, tmp_path):
    out, waits = tmp_path / "answers.jsonl", []
    answers = [rate_limit(MINUTE), *ORDERS_ANSWERS]
    summary, _ = await run(ro_pool, mcp_db, [ORDERS], answers, out, waits=waits)
    assert waits == [2.0]
    assert summary.stopped is None
    assert read_lines(out)[0].ex == 1


@pytest.mark.db
async def test_daily_limit_stops_without_a_line(ro_pool, mcp_db, tmp_path):
    out, waits = tmp_path / "answers.jsonl", []
    summary, _ = await run(ro_pool, mcp_db, [ORDERS, STATES], [rate_limit(DAY)], out, waits=waits)
    assert "daily" in summary.stopped
    assert waits == []
    assert read_lines(out) == []


@pytest.mark.db
async def test_too_many_minute_limits_stop_the_run(ro_pool, mcp_db, tmp_path):
    out, waits = tmp_path / "answers.jsonl", []
    answers = [rate_limit(MINUTE)] * (MAX_WAITS + 1)
    summary, _ = await run(ro_pool, mcp_db, [ORDERS], answers, out, waits=waits)
    assert len(waits) == MAX_WAITS
    assert "per-minute" in summary.stopped
    assert read_lines(out) == []


@pytest.mark.db
async def test_oneshot_config(ro_pool, mcp_db, tmp_path):
    out = tmp_path / "answers.jsonl"
    summary, model = await run(
        ro_pool, mcp_db, [ORDERS], ["SELECT count(*) FROM orders"], out, config="oneshot"
    )
    line = read_lines(out)[0]
    assert (line.ex, line.status, line.stats.llm_calls) == (1, "answered", 1)
    assert "CREATE TABLE orders" in model.calls[0][-1].content
    assert "-- How many orders?" in model.calls[0][-1].content


@pytest.mark.db
async def test_an_unexpected_error_is_written_then_asked_again(ro_pool, mcp_db, tmp_path):
    out = tmp_path / "answers.jsonl"
    await run(ro_pool, mcp_db, [ORDERS], [ValueError("boom")], out)
    line = read_lines(out)[0]
    assert (line.status, line.ex, line.error) == ("error", 0, "ValueError: boom")
    assert drop_errors(out) == 1
    await run(ro_pool, mcp_db, [ORDERS], ORDERS_ANSWERS, out)
    assert [(line.status, line.ex) for line in read_lines(out)] == [("answered", 1)]


def test_a_cut_last_line_is_dropped(tmp_path):
    out = tmp_path / "answers.jsonl"
    line = AnswerLine(
        question_id=1, db_id="d", difficulty="simple", config="c", model="m", status="answered"
    )
    out.write_text(line.model_dump_json() + "\n" + '{"question_id": 2, "db', encoding="utf-8")
    assert [line.question_id for line in read_lines(out)] == [1]
    assert out.read_text(encoding="utf-8").endswith("}\n")


def test_rate_limit_kind():
    assert rate_limit_kind(rate_limit(MINUTE)) == "minute"
    assert rate_limit_kind(rate_limit(DAY)) == "day"
    assert rate_limit_kind(ValueError("x")) is None
    wrapped = RuntimeError("graph failed")
    wrapped.__cause__ = rate_limit(DAY)
    assert rate_limit_kind(wrapped) == "day"
    assert rate_limit_kind(ExceptionGroup("g", [rate_limit(MINUTE)])) == "minute"


def test_results_path_names_the_run():
    path = results_path("subset100", "agent", "ollama:qwen2.5-coder:7b")
    assert path.parts[-4:] == ("subset100", "agent", "ollama_qwen2.5-coder_7b", "answers.jsonl")
    assert json.dumps(str(path))


@pytest.mark.db
async def test_the_agent_receives_the_external_knowledge(ro_pool, mcp_db, tmp_path):
    hint = "a canceled order has order_status = 'canceled'"
    question = ORDERS.model_copy(update={"evidence": hint})
    _, model = await run(ro_pool, mcp_db, [question], ORDERS_ANSWERS, tmp_path / "a.jsonl")
    assert any(hint in call[-1].content for call in model.calls)


@pytest.mark.db
async def test_oneshot_uses_the_tables_of_the_question_database(ro_pool, bird_meta_db, tmp_path):
    question = BirdQuestion(
        question_id=7,
        db_id="superhero",
        question="How many heroes?",
        SQL="SELECT count(*) FROM superhero",
        difficulty="simple",
    )
    model = ScriptedModel(answers=["SELECT count(*) FROM superhero"])
    async with in_memory_database(ro_pool) as db:
        with psycopg.connect(bird_meta_db.readonly_dsn, autocommit=True) as conn:
            await run_questions(
                [question],
                config="oneshot",
                model_name="scripted",
                models=[model],
                db=db,
                conn=conn,
                out_path=tmp_path / "answers.jsonl",
            )
    prompt = model.calls[0][-1].content
    assert "CREATE TABLE superhero" in prompt
    assert "CREATE TABLE atom" not in prompt
    assert read_lines(tmp_path / "answers.jsonl")[0].ex == 1
