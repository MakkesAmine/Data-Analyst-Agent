"""The examples answered in advance: shown at once and free, with no call to the model."""

import json

import pytest
from support.api_client import ANSWERED, QUESTION, STEPS, make_settings, running, understood
from support.fake_model import ScriptedModel
from support.mcp_memory import in_memory_database

from agent_api.examples import compute_examples
from agent_api.graph import AgentContext

EXAMPLE = {
    "question": "Which state has the most customers?",
    "steps": [{"step": "understand", "seconds": 0.5}],
    "answer": {"status": "answered", "explanation": "SP has 2 customers.", "figures": []},
}


@pytest.mark.db
async def test_the_examples_come_from_their_file(ro_pool, tmp_path):
    path = tmp_path / "examples.json"
    path.write_text(json.dumps([EXAMPLE]), encoding="utf-8")
    model = ScriptedModel(answers=[])  # any call would fail the test
    async with running(ro_pool, model, make_settings(examples_file=path)) as (client, _):
        response = await client.get("/api/examples")
    assert response.json() == [EXAMPLE]


@pytest.mark.db
async def test_without_the_file_there_is_no_example(ro_pool, tmp_path):
    settings = make_settings(examples_file=tmp_path / "missing.json")
    async with running(ro_pool, ScriptedModel(answers=[]), settings) as (client, _):
        response = await client.get("/api/examples")
    assert response.json() == []


@pytest.mark.db
async def test_computing_the_examples_keeps_the_answered_questions(ro_pool):
    off_topic = understood("off_topic", language="en", restated="Will it rain?")
    model = ScriptedModel(answers=[*ANSWERED, off_topic])
    async with in_memory_database(ro_pool) as db:
        context = AgentContext(models=[model], db=db)
        examples = await compute_examples([QUESTION, "Will it rain?"], context)
    assert [example["question"] for example in examples] == [QUESTION]
    assert [step["step"] for step in examples[0]["steps"]] == STEPS
    answer = examples[0]["answer"]
    assert answer["status"] == "answered"
    assert [figure["text"] for figure in answer["figures"]] == ["2", "1"]
    json.dumps(examples)  # written as it is to examples.json
