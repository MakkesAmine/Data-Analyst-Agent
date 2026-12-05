"""Tests for the chat-model factory (no call to a real provider)."""

import asyncio
import time

import groq
import httpx
import pytest
from langchain_core.runnables import RunnableLambda
from langchain_groq import ChatGroq
from langchain_ollama import ChatOllama

from agent_api import llm


def rate_limit_error() -> groq.RateLimitError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return groq.RateLimitError(
        "rate limit reached", response=httpx.Response(429, request=request), body=None
    )


def test_parse_ollama_spec_keeps_tag():
    assert llm.parse_spec("ollama:qwen2.5-coder:7b") == ("ollama", "qwen2.5-coder:7b")


def test_parse_groq_spec():
    assert llm.parse_spec("groq:openai/gpt-oss-120b") == ("groq", "openai/gpt-oss-120b")


def test_unknown_provider_raises():
    with pytest.raises(ValueError, match="provider"):
        llm.parse_spec("openai:gpt-4o")


@pytest.mark.parametrize("spec", ["qwen2.5-coder", "groq:", ""])
def test_spec_without_colon_or_model_raises(spec):
    with pytest.raises(ValueError):
        llm.parse_spec(spec)


def test_groq_keys_in_order_skipping_empty():
    env = {"GROQ_API_KEY": "a", "GROQ_API_KEY2": "", "GROQ_API_KEY3": "c"}
    assert llm.groq_api_keys(env) == ["a", "c"]


def test_groq_keys_empty_env():
    assert llm.groq_api_keys({}) == []


def test_plan_attempts_rotates_keys_then_models():
    attempts = llm.plan_attempts(["groq:m1", "groq:m2", "ollama:local"], n_groq_keys=3)
    assert attempts == [
        ("groq:m1", 0),
        ("groq:m1", 1),
        ("groq:m1", 2),
        ("groq:m2", 0),
        ("groq:m2", 1),
        ("groq:m2", 2),
        ("ollama:local", None),
    ]


def test_plan_attempts_groq_without_key_raises():
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        llm.plan_attempts(["groq:m1"], n_groq_keys=0)


def test_make_chat_model_types():
    assert isinstance(llm.make_chat_model("ollama:qwen2.5-coder:7b"), ChatOllama)
    groq_model = llm.make_chat_model("groq:openai/gpt-oss-20b", api_key="test-key")
    assert isinstance(groq_model, ChatGroq)
    assert groq_model.max_retries == 0


def test_ollama_defaults_fit_a_small_gpu(monkeypatch):
    monkeypatch.delenv("OLLAMA_NUM_PREDICT", raising=False)
    monkeypatch.delenv("OLLAMA_NUM_CTX", raising=False)
    monkeypatch.delenv("OLLAMA_THINK", raising=False)
    monkeypatch.delenv("OLLAMA_TIMEOUT_S", raising=False)
    model = llm.make_chat_model("ollama:qwen3.5:4b")
    assert model.num_ctx == llm.DEFAULT_OLLAMA_NUM_CTX
    assert model.reasoning is False
    assert model.client_kwargs["timeout"] == llm.DEFAULT_OLLAMA_TIMEOUT_S
    # A model that loops would otherwise write until its whole context is full, and on:
    # on 05/12/2026 qwen2.5-coder wrote for 33 minutes.
    assert model.num_predict == llm.DEFAULT_OLLAMA_NUM_PREDICT


def test_ollama_settings_from_env(monkeypatch):
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")
    monkeypatch.setenv("OLLAMA_THINK", "on")
    monkeypatch.setenv("OLLAMA_NUM_PREDICT", "512")
    model = llm.make_chat_model("ollama:qwen3.5:4b")
    assert model.num_ctx == 8192
    assert model.reasoning is True
    assert model.num_predict == 512


def test_build_models_order(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GROQ_API_KEY2", "k2")
    monkeypatch.delenv("GROQ_API_KEY3", raising=False)
    models = llm.build_models("groq:a", ["groq:b"])
    assert [(m.model_name, m.groq_api_key.get_secret_value()) for m in models] == [
        ("a", "k1"),
        ("a", "k2"),
        ("b", "k1"),
        ("b", "k2"),
    ]
    local = llm.build_models("ollama:m")
    assert len(local) == 1
    assert isinstance(local[0], ChatOllama)


def test_rotation_moves_on_after_rate_limit():
    def limited(_):
        raise rate_limit_error()

    chain = llm.with_rotation([RunnableLambda(limited), RunnableLambda(lambda _: "ok")])
    assert chain.invoke("question") == "ok"


def test_rotation_does_not_hide_other_errors():
    def broken(_):
        raise ValueError("bad prompt")

    chain = llm.with_rotation([RunnableLambda(broken), RunnableLambda(lambda _: "ok")])
    with pytest.raises(ValueError, match="bad prompt"):
        chain.invoke("question")


async def test_a_silent_ollama_server_is_given_up(monkeypatch):
    """A stuck Ollama made an evaluation wait for hours: a call now has a time limit."""
    stop = asyncio.Event()

    async def never_answers(reader, writer):
        await stop.wait()
        writer.close()

    server = await asyncio.start_server(never_answers, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setenv("OLLAMA_BASE_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("OLLAMA_TIMEOUT_S", "0.5")
    model = llm.make_chat_model("ollama:qwen2.5-coder:7b")
    started = time.perf_counter()
    try:
        with pytest.raises(httpx.TimeoutException):
            # Bounded here too: without a limit in the client, the call would wait forever.
            await asyncio.wait_for(model.ainvoke("hello"), timeout=10)
    finally:
        stop.set()
        server.close()
        await server.wait_closed()
    assert time.perf_counter() - started < 5
