"""Thin wrapper around an OpenAI-compatible chat API (OpenRouter) with retries."""
from __future__ import annotations

import time

from openai import APIConnectionError, APIStatusError, OpenAI, RateLimitError

from rag.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_SEED, LLM_TEMPERATURE

_client: OpenAI | None = None


def get_client() -> OpenAI:
    global _client
    if _client is None:
        if not LLM_API_KEY or not LLM_MODEL:
            raise RuntimeError("Set LLM_API_KEY and LLM_MODEL (and LLM_BASE_URL) in .env")
        _client = OpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)
    return _client


def chat(messages: list[dict], tools: list[dict] | None = None, max_tokens: int = 800,
         retries: int = 3):
    """Call the model. Retries rate limits and transient server errors with exponential backoff."""
    kwargs = dict(model=LLM_MODEL, messages=messages, temperature=LLM_TEMPERATURE,
                  seed=LLM_SEED, max_tokens=max_tokens)
    if tools:
        kwargs["tools"] = tools
    delay = 1.5
    for attempt in range(retries + 1):
        try:
            return get_client().chat.completions.create(**kwargs)
        except (RateLimitError, APIConnectionError):
            if attempt == retries:
                raise
        except APIStatusError as e:
            if e.status_code < 500 or attempt == retries:
                raise
        time.sleep(delay)
        delay *= 2
