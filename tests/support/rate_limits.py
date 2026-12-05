"""Groq's rate-limit errors, built as the groq client raises them (HTTP 429)."""

import groq
import httpx

MINUTE = "Rate limit reached for model `m` on tokens per minute (TPM): Limit 8000. Try in 2s."
DAY = "Rate limit reached for model `m` on tokens per day (TPD): Limit 200000. Try in 9m."


def rate_limit(message: str, retry_after: str | None = "2") -> groq.RateLimitError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    headers = {"retry-after": retry_after} if retry_after else {}
    response = httpx.Response(429, request=request, headers=headers)
    return groq.RateLimitError(message, response=response, body=None)
