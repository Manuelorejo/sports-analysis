"""Shared HTTP plumbing: one cached session, per-host throttling, retries with backoff.

Every source module goes through `fetch()`. Cache hits never touch the network
and are not throttled; only real requests wait `min_delay_seconds` per host.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlparse

import requests
import requests_cache

from scout.config import get_settings

log = logging.getLogger(__name__)

RETRY_STATUSES = {429, 500, 502, 503, 504}
# Bot protection (e.g. AWS WAF in front of Transfermarkt) answers suspicious requests with
# an empty "202 Accepted" challenge page that only a JavaScript browser can solve. We don't
# try to get around it: wait, retry a couple of times, then report it plainly.
CHALLENGE_RETRIES = 2


def _is_challenge(r) -> bool:
    return r.status_code == 202 or "x-amzn-waf-action" in {k.lower() for k in r.headers}


class SourceError(RuntimeError):
    """A source could not return usable data. Callers degrade gracefully on this."""

    def __init__(self, source: str, message: str, status: int | None = None):
        super().__init__(f"[{source}] {message}")
        self.source = source
        self.status = status


@dataclass
class Response:
    status: int
    text: str
    headers: dict[str, str]
    from_cache: bool
    url: str

    def json(self):
        import json

        return json.loads(self.text)


class _HostThrottle:
    def __init__(self) -> None:
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str, min_delay: float) -> None:
        with self._lock:
            now = time.monotonic()
            ready_at = self._last.get(host, 0.0) + min_delay
            sleep_for = max(0.0, ready_at - now)
            self._last[host] = now + sleep_for
        if sleep_for:
            time.sleep(sleep_for)


_throttle = _HostThrottle()


@lru_cache(maxsize=1)
def session() -> requests_cache.CachedSession:
    s = get_settings()
    s.cache_dir.mkdir(parents=True, exist_ok=True)
    sess = requests_cache.CachedSession(
        str(s.cache_dir / "http_cache"),
        backend="sqlite",
        expire_after=s.ttl_stats,
        allowable_codes=(200,),
        stale_if_error=True,           # serve an expired copy if the site is down
    )
    sess.headers.update({"User-Agent": s.user_agent, "Accept-Language": "en-US,en;q=0.9"})
    return sess


def fetch(
    url: str,
    *,
    source: str,
    ttl: int | None = None,
    params: dict | None = None,
    headers: dict | None = None,
    min_delay: float | None = None,
    should_retry=None,
    on_response=None,
) -> Response:
    """
    should_retry(resp) -> bool  overrides the default "retry on 429/5xx" rule.
    on_response(resp)           is called for every network (non-cache) response,
                                e.g. to record quota headers.
    """
    """GET with cache, per-host throttle and retry/backoff. Raises SourceError on failure."""
    cfg = get_settings()
    sess = session()
    host = urlparse(url).netloc
    delay = cfg.min_delay_seconds if min_delay is None else min_delay
    if ttl == 0:
        expire = requests_cache.DO_NOT_CACHE
    else:
        expire = cfg.ttl_stats if ttl is None else ttl
        # Fresh cache hit: no throttle, no network.
        cached = sess.get(url, params=params, headers=headers, only_if_cached=True, expire_after=expire)
        if cached.status_code == 200 and getattr(cached, "from_cache", False):
            return Response(200, cached.text, dict(cached.headers), True, cached.url)

    last_error = "unknown error"
    for attempt in range(cfg.max_retries + 1):
        _throttle.wait(host, delay)
        try:
            r = sess.get(url, params=params, headers=headers, timeout=30, expire_after=expire)
        except requests.RequestException as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            _backoff(attempt, None)
            continue

        from_cache = bool(getattr(r, "from_cache", False))
        if on_response and not from_cache:
            on_response(r)
        if _is_challenge(r):
            if attempt < min(CHALLENGE_RETRIES, cfg.max_retries):
                last_error = f"HTTP {r.status_code} bot check"
                _backoff(attempt, r.headers.get("Retry-After"))
                continue
            raise SourceError(source, f"the site's bot protection blocked the request (HTTP {r.status_code} "
                                      "challenge page). This usually clears after a few minutes; it is more "
                                      "common from cloud servers than from a home connection.",
                              status=r.status_code)
        if r.status_code == 200:
            log.debug("%s %s (%s)", source, r.url, "cache" if from_cache else "network")
            return Response(r.status_code, r.text, dict(r.headers), from_cache, r.url)
        retryable = should_retry(r) if should_retry else r.status_code in RETRY_STATUSES
        if retryable and attempt < cfg.max_retries:
            last_error = f"HTTP {r.status_code}"
            _backoff(attempt, r.headers.get("Retry-After"))
            continue
        raise SourceError(source, f"HTTP {r.status_code} for {r.url}", status=r.status_code)
    raise SourceError(source, f"gave up after {cfg.max_retries + 1} attempts: {last_error}")


def _backoff(attempt: int, retry_after: str | None) -> None:
    if retry_after and retry_after.isdigit():
        wait = min(int(retry_after), 120)
    else:
        wait = min(2 ** attempt * 2, 60) + random.uniform(0, 1)
    log.warning("retrying in %.1fs", wait)
    time.sleep(wait)
