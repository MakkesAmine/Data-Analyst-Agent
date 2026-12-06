"""The description of the data the agent answers about, read from one JSON file (dataset.json).

It gives the interface what is specific to the data: a name, a one-line summary and the questions
to start from. It also lists the questions to answer in advance (uv run python -m
agent_api.examples). Nothing about a particular database is written in the interface's code, so
using another database means writing another file. The file is checked when the API starts: a
mistake in it stops the start with a message that names the file and the field.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

QUESTION_MAX_CHARS = 500  # what the API accepts as a question

type Question = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=QUESTION_MAX_CHARS)
]
type Icon = Literal["bars", "people", "truck", "star"]


class Theme(BaseModel):
    """A group of starter questions, with a title and one of the interface's icons."""

    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    icon: Icon = "bars"
    questions: Annotated[list[Question], Field(min_length=1, max_length=6)]


class Dataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    starters: Annotated[list[Theme], Field(max_length=6)] = []
    examples: Annotated[list[Question], Field(max_length=12)] = []

    def public(self) -> dict[str, Any]:
        """What the interface gets (the examples are answered by the script, not shown)."""
        return self.model_dump(include={"name", "summary", "starters"})


def load_dataset(path: Path, database: str) -> Dataset:
    """The dataset described by the file; a missing file gives one named after the database."""
    if not path.exists():
        return Dataset(name=database)
    try:
        dataset = Dataset.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: not valid JSON ({error})") from None
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in problem['loc']) or 'the file'}: {problem['msg']}"
            for problem in error.errors()
        )
        raise ValueError(f"{path}: {problems}") from None
    return dataset if dataset.name else dataset.model_copy(update={"name": database})
