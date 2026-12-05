"""Chat-model factory.

A model is named by a spec "<provider>:<model>", for example
"groq:openai/gpt-oss-120b" or "ollama:qwen2.5-coder:7b".
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

import groq
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable

PROVIDERS = ("ollama", "groq")
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
# Ollama otherwise loads a model with its full context (262,144 tokens for qwen3.5): 14 GB,
# mostly on the CPU. 16,384 tokens keep qwen3.5:4b entirely on a 6 GB GPU (measured 05/12/2026).
DEFAULT_OLLAMA_NUM_CTX = 16384
# A call longer than this fails instead of waiting: on 05/12/2026 a stuck Ollama held an
# evaluation for almost two hours. The slowest normal call measured took 55 s (qwen3.5:4b,
# thinking on).
DEFAULT_OLLAMA_TIMEOUT_S = 300.0
# The longest answer a step needs (a query, an explanation) is a few hundred tokens. Without a
# limit, a model that loops writes until its context is full and on: qwen2.5-coder wrote for
# 33 minutes on 05/12/2026 (the time limit above counts between two tokens, not in total).
DEFAULT_OLLAMA_NUM_PREDICT = 1024
FALLBACK_ERRORS: tuple[type[BaseException], ...] = (
    groq.RateLimitError,
    groq.AuthenticationError,
    groq.PermissionDeniedError,
)


def errors_in(error: BaseException) -> list[BaseException]:
    """The error, the errors it was raised from, and those inside exception groups."""
    found, queue = [], [error]
    while queue:
        current = queue.pop()
        if current in found:
            continue
        found.append(current)
        if isinstance(current, BaseExceptionGroup):
            queue.extend(current.exceptions)
        queue.extend(cause for cause in (current.__cause__, current.__context__) if cause)
    return found


def rate_limit_error(error: BaseException) -> groq.RateLimitError | None:
    """The rate-limit error found in error, its causes or its groups."""
    return next((e for e in errors_in(error) if isinstance(e, groq.RateLimitError)), None)


def rate_limit_kind(error: BaseException) -> Literal["minute", "day"] | None:
    """Which limit the provider reached: per minute (wait) or per day (stop), or None."""
    limit = rate_limit_error(error)
    if limit is None:
        return None
    return "day" if "per day" in str(limit).lower() else "minute"


def parse_spec(spec: str) -> tuple[str, str]:
    """Split "<provider>:<model>" at the first colon (Ollama tags contain colons too)."""
    provider, separator, model = spec.partition(":")
    if not separator or not model:
        raise ValueError(f"model spec must look like 'provider:model', got {spec!r}")
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}; expected one of {PROVIDERS}")
    return provider, model


def groq_api_keys(env: Mapping[str, str] | None = None) -> list[str]:
    env = os.environ if env is None else env
    names = ["GROQ_API_KEY"]
    index = 2
    while f"GROQ_API_KEY{index}" in env:
        names.append(f"GROQ_API_KEY{index}")
        index += 1
    return [env[name].strip() for name in names if env.get(name, "").strip()]


def plan_attempts(specs: Sequence[str], n_groq_keys: int) -> list[tuple[str, int | None]]:
    attempts: list[tuple[str, int | None]] = []
    for spec in specs:
        provider, _ = parse_spec(spec)
        if provider == "groq":
            if n_groq_keys == 0:
                raise ValueError(f"{spec} needs GROQ_API_KEY in .env")
            attempts.extend((spec, key_index) for key_index in range(n_groq_keys))
        else:
            attempts.append((spec, None))
    return attempts


def make_chat_model(
    spec: str, *, api_key: str | None = None, temperature: float = 0.0
) -> BaseChatModel:
    """Build one chat model."""
    provider, model = parse_spec(spec)
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        base_url = os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL)
        num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", DEFAULT_OLLAMA_NUM_CTX))
        # Thinking off by default: qwen3.5:4b took 55 s instead of 0.4 s for the same query.
        # Models without a thinking mode accept the setting and ignore it.
        think = os.environ.get("OLLAMA_THINK", "off").strip().lower() == "on"
        timeout = float(os.environ.get("OLLAMA_TIMEOUT_S", DEFAULT_OLLAMA_TIMEOUT_S))
        num_predict = int(os.environ.get("OLLAMA_NUM_PREDICT", DEFAULT_OLLAMA_NUM_PREDICT))
        return ChatOllama(
            model=model,
            base_url=base_url,
            temperature=temperature,
            num_ctx=num_ctx,
            reasoning=think,
            num_predict=num_predict,
            client_kwargs={"timeout": timeout},  # passed to httpx
        )

    from langchain_groq import ChatGroq

    key = api_key or next(iter(groq_api_keys()), None)
    if not key:
        raise ValueError(f"{spec} needs GROQ_API_KEY in .env")
    return ChatGroq(model=model, api_key=key, temperature=temperature, max_retries=0)


def with_rotation(models: Sequence[Runnable]) -> Runnable:
    if not models:
        raise ValueError("at least one model is required")
    first, *rest = models
    if not rest:
        return first
    return first.with_fallbacks(rest, exceptions_to_handle=FALLBACK_ERRORS)


def build_models(primary: str, fallbacks: Sequence[str] = ()) -> list[BaseChatModel]:
    """The chat models, in the order they are tried."""
    keys = groq_api_keys()
    return [
        make_chat_model(spec, api_key=keys[key_index] if key_index is not None else None)
        for spec, key_index in plan_attempts([primary, *fallbacks], len(keys))
    ]


def build_chat_model(primary: str, fallbacks: Sequence[str] = ()) -> Runnable:
    return with_rotation(build_models(primary, fallbacks))


def _ping(spec: str) -> int:
    """Send a tiny prompt to check that the model answers. Never prints a key."""
    provider, _ = parse_spec(spec)
    keys = groq_api_keys() if provider == "groq" else [None]
    if provider == "groq" and not keys:
        print("no GROQ_API_KEY in .env")
        return 1
    failures = 0
    for number, key in enumerate(keys, start=1):
        label = f"key {number}" if provider == "groq" else "local"
        started = time.perf_counter()
        try:
            reply = make_chat_model(spec, api_key=key).invoke("Reply with one word: pong")
            seconds = time.perf_counter() - started
            text = str(reply.content).strip().replace("\n", " ")[:40]
            print(f"{spec} [{label}]: OK in {seconds:.1f}s -> {text!r}")
        except Exception as error:
            failures += 1
            print(f"{spec} [{label}]: FAILED ({type(error).__name__}: {str(error)[:120]})")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] != "ping":
        print("usage: python -m agent_api.llm ping <provider:model>")
        return 2
    from dotenv import load_dotenv

    load_dotenv(Path.cwd() / ".env")
    return _ping(args[1])


if __name__ == "__main__":
    sys.exit(main())
