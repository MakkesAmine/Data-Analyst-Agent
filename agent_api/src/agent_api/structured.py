"""Talking to a chat model: read JSON and SQL from its answers, and count what it costs.

Small local models often wrap their answer in prose or in a ``` block, or think aloud inside
<think> tags first. The extraction functions accept all of these forms.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables import Runnable
from pydantic import BaseModel, ValidationError

RETRY_MESSAGE = (
    "Your previous answer was not valid: {error}. "
    "Answer again with only the JSON object, nothing else."
)
ERROR_MAX_CHARS = 500

_THINKING = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_JSON_BLOCK = re.compile(r"```json[ \t]*\r?\n?(.*?)```", re.DOTALL | re.IGNORECASE)
# A fenced block, with an optional language tag on its first line.
_FENCED_BLOCK = re.compile(r"```(?:[\w+-]*[ \t]*\r?\n)?(.*?)```", re.DOTALL)
# SELECT, or WITH followed by a CTE name and AS: "with the count" in a sentence does not match.
_SQL_START = re.compile(
    r"\bSELECT\b|\bWITH\s+(?:RECURSIVE\s+)?(?:\w+|\"[^\"]+\")\s*(?:\([^)]*\)\s*)?AS\b",
    re.IGNORECASE,
)


class RunStats(BaseModel):
    """What answering one question cost, for the evaluation."""

    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    format_retries: int = 0
    corrections: int = 0
    explore_calls: int = 0

    def __add__(self, other: RunStats) -> RunStats:
        return RunStats(
            **{name: getattr(self, name) + getattr(other, name) for name in RunStats.model_fields}
        )

    @classmethod
    def of(cls, message: AIMessage) -> RunStats:
        """One model call, with its tokens when the provider reports them."""
        usage = message.usage_metadata or {}
        return cls(
            llm_calls=1,
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
        )


def strip_thinking(text: str) -> str:
    return _THINKING.sub("", text)


def _first_object(text: str) -> str | None:
    decoder = json.JSONDecoder()
    for brace in re.finditer(r"\{", text):
        try:
            value, end = decoder.raw_decode(text, brace.start())
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return text[brace.start() : end]
    return None


def extract_json(text: str) -> str:
    """The JSON object of a model's answer: the one in a ```json block, else the first one."""
    text = strip_thinking(text)
    block = _JSON_BLOCK.search(text)
    candidates = [block.group(1), text] if block else [text]
    for candidate in candidates:
        found = _first_object(candidate)
        if found is not None:
            return found
    raise ValueError("no JSON object in the answer")


def _first_statement(sql: str) -> str:
    """Cut at the first ';' outside quotes: drops a sentence written after the query."""
    quote = None
    for index, char in enumerate(sql):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == ";":
            return sql[:index]
    return sql


def extract_sql(text: str) -> str:
    """The query of a model's answer.

    The first ``` block that contains a query (else the first block); without a block, the
    text from the first SELECT or WITH; else the whole text. Only the first statement is kept.
    The result is not checked here: the SQL guard does that, so "DROP TABLE x" comes back
    as it is and gets refused there.
    """
    text = strip_thinking(text)
    blocks = [match.group(1) for match in _FENCED_BLOCK.finditer(text)]
    if blocks:
        sql = next((block for block in blocks if _SQL_START.search(block)), blocks[0])
    else:
        start = _SQL_START.search(text)
        sql = text[start.start() :] if start else text
    return _first_statement(sql).strip()


def _describe(error: ValueError) -> str:
    """A short error for the model: the field and the problem, without Pydantic's links."""
    if isinstance(error, ValidationError):
        problems = [
            f"{'.'.join(str(part) for part in problem['loc']) or 'answer'}: {problem['msg']}"
            for problem in error.errors(include_url=False)
        ]
        return "; ".join(problems)[:ERROR_MAX_CHARS]
    return str(error)[:ERROR_MAX_CHARS]


async def ask_text(llm: Runnable, messages: Sequence[BaseMessage]) -> tuple[AIMessage, RunStats]:
    message = await llm.ainvoke(list(messages))
    return message, RunStats.of(message)


async def ask_json[T: BaseModel](
    llm: Runnable, messages: Sequence[BaseMessage], schema: type[T]
) -> tuple[T | None, RunStats]:
    """Ask for a JSON object; one more try, with the error, if the answer is not valid.

    None after two invalid answers: the caller then uses its own fallback rule.
    """
    message, stats = await ask_text(llm, messages)
    try:
        return schema.model_validate_json(extract_json(message.text)), stats
    except ValueError as error:
        retry = HumanMessage(RETRY_MESSAGE.format(error=_describe(error)))
    second, more = await ask_text(llm, [*messages, message, retry])
    stats = stats + more + RunStats(format_retries=1)
    try:
        return schema.model_validate_json(extract_json(second.text)), stats
    except ValueError:
        return None, stats
