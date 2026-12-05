"""A chat model with answers written in advance, to test the agent without a real model."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field, SkipValidation


class ScriptedModel(BaseChatModel):
    """Gives its answers in order and keeps every list of messages it received.

    One call too many fails the test: the model has no answer left for it. An exception among
    the answers is raised instead, like a provider error (a rate limit, for example).
    """

    # Not validated: AIMessage's own validator fails on a plain string inside the union.
    answers: SkipValidation[list[AIMessage | str | Exception]]
    calls: list[list[BaseMessage]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls.append(list(messages))
        number = len(self.calls)
        if number > len(self.answers):
            raise AssertionError(f"the scripted model has no answer for call {number}")
        answer = self.answers[number - 1]
        if isinstance(answer, Exception):
            raise answer
        message = AIMessage(answer) if isinstance(answer, str) else answer.model_copy()
        return ChatResult(generations=[ChatGeneration(message=message)])

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> ScriptedModel:
        return self
