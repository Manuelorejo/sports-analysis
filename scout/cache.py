"""Second-level cache for parsed, JSON-able results that must outlive a Streamlit Cloud container.

The HTTP layer already caches raw responses on local disk (`requests-cache`), but
Streamlit Cloud wipes the disk on restart. This keeps small parsed payloads
(profiles, injury lists) in Supabase's `http_cache` table. Without Supabase it
falls back to an in-process dict, so callers never need to branch.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from scout.db import supabase_client

log = logging.getLogger(__name__)
_memory: dict[str, tuple[float, Any]] = {}


def cached_json(key: str, source: str, ttl: int, producer: Callable[[], Any]) -> Any:
    client = supabase_client()
    now = datetime.now(timezone.utc)
    if client is None:
        hit = _memory.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        value = producer()
        _memory[key] = (time.time() + ttl, value)
        return value

    try:
        rows = (client.table("http_cache").select("payload,expires_at").eq("key", key)
                .gt("expires_at", now.isoformat()).limit(1).execute().data)
        if rows:
            return rows[0]["payload"]
    except Exception as exc:  # cache trouble must never break a report
        log.warning("cache read failed for %s: %s", key, exc)

    value = producer()
    try:
        client.table("http_cache").upsert({
            "key": key, "source": source, "payload": value, "fetched_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=ttl)).isoformat()}).execute()
    except Exception as exc:
        log.warning("cache write failed for %s: %s", key, exc)
    return value
