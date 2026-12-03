"""Groq chat client: JSON responses, free-tier rate-limit handling, no surprises.

Free tier (measured Dec 2026, gpt-oss-20b): ~8,000 tokens/minute, 1,000 requests/day.
The SDK already retries 429/5xx with backoff; we raise its retry count and add one
extra retry when the model returns invalid JSON.
"""
from __future__ import annotations

import json
import logging
import time
from functools import lru_cache

from scout.config import get_settings

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _make_client(api_key: str):
    import groq  # noqa: PLC0415

    return groq.Groq(api_key=api_key, max_retries=5, timeout=90)


def _client():
    """The Groq client, or None without a key.

    A missing key is re-checked on every call (settings are reloaded once), so a key
    added to .env while Streamlit is running is picked up without a restart.
    """
    key = get_settings().groq_api_key
    if not key:
        get_settings.cache_clear()
        key = get_settings().groq_api_key
    return _make_client(key) if key else None


def available() -> bool:
    return _client() is not None


def chat_json(system: str, user: str, *, fast: bool = False, max_tokens: int = 2000,
              temperature: float = 0.4) -> dict:
    """Send one chat turn and return the parsed JSON object the model produced."""
    client = _client()
    if client is None:
        raise LLMError("GROQ_API_KEY not set")
    cfg = get_settings()
    model = cfg.groq_fast_model if fast else cfg.groq_model
    import groq  # noqa: PLC0415

    last = None
    for attempt in range(2):
        try:
            t = time.time()
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                temperature=temperature if attempt == 0 else 0.1,
                max_completion_tokens=max_tokens,
                reasoning_effort="low" if fast else "medium",
            )
            content = resp.choices[0].message.content or ""
            log.info("groq %s: %d tokens in %.1fs", model, resp.usage.total_tokens, time.time() - t)
            return json.loads(content)
        except json.JSONDecodeError as exc:
            last = exc
            log.warning("groq returned invalid JSON (attempt %d)", attempt + 1)
        except groq.APIError as exc:
            raise LLMError(f"Groq API error: {exc}") from exc
    raise LLMError(f"model did not return valid JSON: {last}")
