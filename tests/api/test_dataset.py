"""The description of the data: one file that names it, summarizes it and lists the questions to
start from and the examples to answer in advance. The interface shows it; nothing about Olist is
written in the interface's code."""

import json
from pathlib import Path

import pytest
from support.api_client import make_settings, running
from support.fake_model import ScriptedModel

from agent_api.api_settings import ApiSettings
from agent_api.dataset import QUESTION_MAX_CHARS, Dataset, load_dataset
from agent_api.examples import load_examples

VALID = {
    "name": "Bookshop",
    "summary": "Orders of a small online bookshop, 2024.",
    "starters": [
        {"title": "Sales", "icon": "bars", "questions": ["How many orders were placed in 2024?"]},
        {"title": "Readers", "questions": ["Which 3 cities have the most customers?"]},
    ],
    "examples": ["How many orders were placed in 2024?"],
}


def written(tmp_path: Path, content: object) -> Path:
    path = tmp_path / "dataset.json"
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return path


def test_a_missing_file_gives_a_dataset_named_after_the_database(tmp_path):
    dataset = load_dataset(tmp_path / "missing.json", "mydata")
    assert dataset == Dataset(name="mydata", summary="", starters=[], examples=[])


def test_a_dataset_is_read_from_its_file(tmp_path):
    dataset = load_dataset(written(tmp_path, VALID), "mydata")
    assert dataset.name == "Bookshop"
    assert dataset.summary == "Orders of a small online bookshop, 2024."
    assert [theme.title for theme in dataset.starters] == ["Sales", "Readers"]
    assert [theme.icon for theme in dataset.starters] == ["bars", "bars"]  # bars when not given
    assert dataset.examples == ["How many orders were placed in 2024?"]


def test_without_a_name_the_database_name_is_used(tmp_path):
    dataset = load_dataset(written(tmp_path, {"summary": "Some data."}), "mydata")
    assert (dataset.name, dataset.summary) == ("mydata", "Some data.")


@pytest.mark.parametrize(
    "content, mistake",
    [
        ("{not json", "not valid JSON"),
        ({"starter": []}, "starter"),  # a typo in a key is not ignored
        ({"starters": [{"title": "T", "questions": []}]}, "questions"),
        (
            {"starters": [{"title": "T", "questions": ["x" * (QUESTION_MAX_CHARS + 1)]}]},
            "questions",
        ),
        ({"starters": [{"title": "T", "icon": "rocket", "questions": ["Q?"]}]}, "icon"),
        ({"examples": [""]}, "examples"),
    ],
)
def test_a_file_that_cannot_be_used_stops_the_start_and_names_the_mistake(
    tmp_path, content, mistake
):
    path = written(tmp_path, content)
    with pytest.raises(ValueError) as refused:
        load_dataset(path, "mydata")
    assert str(path) in str(refused.value)
    assert mistake in str(refused.value)


def test_the_settings_point_at_the_shipped_olist_file_by_default():
    settings = ApiSettings(_env_file=None)
    assert settings.dataset_file.name == "dataset.json"
    assert settings.dataset_file.exists()


def test_the_shipped_olist_file_is_complete_and_its_examples_are_answered_in_advance():
    settings = ApiSettings(_env_file=None)
    dataset = load_dataset(settings.dataset_file, "olist")
    assert dataset.name == "Olist"
    assert len(dataset.starters) >= 3
    questions = [question for theme in dataset.starters for question in theme.questions]
    assert len(set(questions)) == len(questions)
    assert any(character in "".join(questions) for character in "éèà")  # French and English
    answered = [example["question"] for example in load_examples(settings.examples_file)]
    assert answered == dataset.examples  # examples.json was computed from this list


@pytest.mark.db
async def test_the_schema_carries_the_dataset_for_the_interface(ro_pool, tmp_path):
    settings = make_settings(dataset_file=written(tmp_path, VALID))
    async with running(ro_pool, ScriptedModel(answers=[]), settings) as (client, _):
        schema = (await client.get("/api/schema")).json()
    assert schema["dataset"]["name"] == "Bookshop"
    assert schema["dataset"]["summary"] == VALID["summary"]
    assert schema["dataset"]["starters"][0] == {
        "title": "Sales",
        "icon": "bars",
        "questions": ["How many orders were placed in 2024?"],
    }
    assert "examples" not in schema["dataset"]  # the answers come from /api/examples


@pytest.mark.db
async def test_without_a_dataset_file_the_schema_names_the_database(ro_pool, tmp_path):
    settings = make_settings(dataset_file=tmp_path / "missing.json")
    async with running(ro_pool, ScriptedModel(answers=[]), settings) as (client, _):
        schema = (await client.get("/api/schema")).json()
    assert schema["dataset"] == {"name": schema["database"], "summary": "", "starters": []}
