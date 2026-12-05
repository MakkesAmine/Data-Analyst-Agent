"""Tests for the model helpers: prompts, JSON and SQL extraction, usage counting."""

import string

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel
from support.fake_model import ScriptedModel

from agent_api.prompts import PROMPT_VERSIONS, load_prompt
from agent_api.structured import RunStats, ask_json, ask_text, extract_json, extract_sql

QUESTION = [HumanMessage("Which tables?")]


class Tables(BaseModel):
    tables: list[str]


def test_extract_json_from_fenced_block():
    text = 'Schema: {"tables": ["x"]}\n```json\n{"tables": ["orders"]}\n```'
    assert extract_json(text) == '{"tables": ["orders"]}'


def test_extract_json_from_prose():
    text = 'Here it is: {"tables": ["a"], "note": "x {y}"} Hope it helps.'
    assert extract_json(text) == '{"tables": ["a"], "note": "x {y}"}'


def test_extract_json_skips_braces_that_are_not_json():
    text = 'Use the {tables} format: {"tables": []}'
    assert extract_json(text) == '{"tables": []}'


def test_extract_json_skips_thinking():
    text = '<think>maybe {"tables": ["wrong"]}</think>{"tables": ["right"]}'
    assert extract_json(text) == '{"tables": ["right"]}'


def test_extract_json_without_object_raises():
    with pytest.raises(ValueError, match="no JSON object"):
        extract_json("I cannot answer that. [1, 2]")


@pytest.mark.parametrize(
    ("text", "sql"),
    [
        ("```sql\nSELECT 1;\n```", "SELECT 1"),
        ("SELECT 1", "SELECT 1"),
        (
            "Here is the query:\nwith t as (select 1) select * from t;",
            "with t as (select 1) select * from t",
        ),
        ("Here is the query with a join:\nSELECT 1", "SELECT 1"),
        ("```\nSELECT 2 ;; \n```", "SELECT 2"),
        ("```SQL\nselect 3\n```\nThis counts rows.", "select 3"),
        ("```text\nThe count.\n```\n```sql\nSELECT 4\n```", "SELECT 4"),
        ("<think>SELECT wrong</think>```sql\nSELECT 5\n```", "SELECT 5"),
        ("SELECT 'a;b' AS x; This returns one row.", "SELECT 'a;b' AS x"),
        ("DROP TABLE orders;", "DROP TABLE orders"),
    ],
)
def test_extract_sql_variants(text, sql):
    assert extract_sql(text) == sql


async def test_ask_text_returns_the_message():
    model = ScriptedModel(answers=["SELECT 1"])
    message, stats = await ask_text(model, QUESTION)
    assert message.content == "SELECT 1"
    assert stats.llm_calls == 1
    assert model.calls == [QUESTION]


async def test_ask_json_valid_first_time():
    model = ScriptedModel(answers=['{"tables": ["orders"]}'])
    value, stats = await ask_json(model, QUESTION, Tables)
    assert value == Tables(tables=["orders"])
    assert stats.llm_calls == 1
    assert stats.format_retries == 0


async def test_ask_json_retries_once_with_the_error():
    model = ScriptedModel(answers=["not json", '{"tables": ["orders"]}'])
    value, stats = await ask_json(model, QUESTION, Tables)
    assert value == Tables(tables=["orders"])
    assert stats.llm_calls == 2
    assert stats.format_retries == 1
    second = model.calls[1]
    assert second[: len(QUESTION)] == QUESTION
    assert second[-2].content == "not json"
    assert "no JSON object" in second[-1].content


async def test_ask_json_retry_names_the_wrong_field():
    model = ScriptedModel(answers=['{"tables": "orders"}', '{"tables": ["orders"]}'])
    value, _ = await ask_json(model, QUESTION, Tables)
    assert value == Tables(tables=["orders"])
    assert "tables" in model.calls[1][-1].content


async def test_ask_json_gives_up_after_two_invalid():
    model = ScriptedModel(answers=["not json", "still not json"])
    value, stats = await ask_json(model, QUESTION, Tables)
    assert value is None
    assert stats.llm_calls == 2
    assert stats.format_retries == 1


async def test_usage_is_counted():
    usage = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    model = ScriptedModel(answers=[AIMessage("SELECT 1", usage_metadata=usage)])
    _, stats = await ask_text(model, QUESTION)
    assert (stats.input_tokens, stats.output_tokens) == (100, 20)


def test_run_stats_add():
    total = RunStats(llm_calls=1, input_tokens=10) + RunStats(llm_calls=2, corrections=1)
    assert total == RunStats(llm_calls=3, input_tokens=10, corrections=1)


async def test_scripted_model_fails_on_an_extra_call():
    model = ScriptedModel(answers=["only one"])
    await ask_text(model, QUESTION)
    with pytest.raises(AssertionError, match="no answer for call 2"):
        await ask_text(model, QUESTION)


def test_every_prompt_loads():
    names = {
        "understand",
        "choose_tables",
        "understand_and_choose",
        "explore",
        "write_sql",
        "choose_chart",
        "explain",
    }
    versions = dict.fromkeys(names, 1) | dict.fromkeys(
        ("explain", "understand", "understand_and_choose"), 2
    )
    assert PROMPT_VERSIONS == versions
    for name in names:
        prompt = load_prompt(name)
        assert (prompt.name, prompt.version) == (name, versions[name])
        identifiers = prompt.template.get_identifiers()
        assert "question" in identifiers
        text = prompt.render(**dict.fromkeys(identifiers, "VALUE"))
        assert "$" not in text


def test_explain_forbids_an_invented_unit():
    # Found in the real trial: amounts in Brazilian reais explained in euros.
    text = load_prompt("explain").template.template
    assert "Never add a currency or a unit" in text


def test_render_needs_every_value():
    with pytest.raises(KeyError, match="question"):
        load_prompt("choose_tables").render(tables="orders", evidence="none")


def test_unknown_prompt():
    with pytest.raises(KeyError, match="unknown prompt"):
        load_prompt("nope")


def test_template_is_a_string_template():
    assert isinstance(load_prompt("write_sql").template, string.Template)
