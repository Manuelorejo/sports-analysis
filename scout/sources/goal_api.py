"""Thin GOAL API client (https://goal-api.com/openapi.json). No official Python SDK exists.

Free plan, measured Dec 2026: 1,000 requests/day (X-RateLimit-Type: DAILY),
plus short per-minute ceilings. Every network response's quota headers are
logged; once X-RateLimit-Remaining reaches `goal_api_reserve` the client
refuses further calls for the day instead of burning the last of the allowance.

Data-quality caveats found while testing (see README "Data sources"):
* /players/{id}/statistics has no season parameter and `minutes` is often 0/null.
* `passesAccuracy` is a count of accurate passes, not a percentage.
* National-team and club records are separate player ids; squads can be
  incomplete. So this client is used only as an optional cross-reference id,
  never as the stats source for percentiles.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from scout.config import get_settings
from scout.sources.http import SourceError, fetch

log = logging.getLogger(__name__)
SOURCE = "goal_api"


class QuotaExhausted(SourceError):
    pass


@dataclass
class Quota:
    limit: int | None = None
    remaining: int | None = None
    reset_epoch: int | None = None


quota = Quota()


@dataclass
class GoalPlayer:
    id: str
    name: str
    team: str | None
    team_id: str | None
    position: str | None   # Goalkeepers | Defenders | Midfielders | Forwards
    age: int | None
    birthdate: str | None


def _record_quota(resp) -> None:
    h = resp.headers
    try:
        quota.limit = int(h.get("x-ratelimit-limit", quota.limit or 0)) or quota.limit
        quota.remaining = int(h["x-ratelimit-remaining"])
        quota.reset_epoch = int(h.get("x-ratelimit-reset", 0)) or quota.reset_epoch
        log.info("GOAL API quota: %s/%s left (type=%s)", quota.remaining, quota.limit,
                 h.get("x-ratelimit-type"))
    except (KeyError, ValueError):
        pass


def _should_retry(resp) -> bool:
    if resp.status_code == 429:
        try:
            code = (resp.json() or {}).get("code") or (resp.json().get("error") or {}).get("code")
        except Exception:
            code = None
        if code == "QUOTA_EXCEEDED":
            quota.remaining = 0
            return False         # daily allowance gone: retrying only wastes time
        return True              # per-minute window: clears within a minute
    return resp.status_code >= 500


def _get(path: str, ttl: int, **params) -> dict:
    cfg = get_settings()
    if not cfg.goal_api_key:
        raise SourceError(SOURCE, "GOAL_API_KEY not set")
    if quota.remaining is not None and quota.remaining <= cfg.goal_api_reserve:
        if not quota.reset_epoch or time.time() < quota.reset_epoch:
            raise QuotaExhausted(SOURCE, f"daily allowance at reserve ({quota.remaining} left)")
    r = fetch(
        cfg.goal_api_base + path,
        source=SOURCE,
        ttl=ttl,
        params={k: v for k, v in params.items() if v is not None},
        headers={"Authorization": f"Bearer {cfg.goal_api_key}"},
        min_delay=1.0,
        should_retry=_should_retry,
        on_response=_record_quota,
    )
    body = r.json()
    if not body.get("success", True):
        raise SourceError(SOURCE, f"API error: {body.get('code') or body.get('message')}")
    return body


def search_players(q: str, limit: int = 10) -> list[GoalPlayer]:
    body = _get("/players/search", get_settings().ttl_search, q=q, limit=limit)
    return [parse_player(p) for p in body.get("data") or []]


def player_statistics(player_id: str) -> dict:
    return _get(f"/players/{player_id}/statistics", get_settings().ttl_stats).get("data") or {}


def parse_player(p: dict) -> GoalPlayer:
    team = p.get("team") or {}
    try:
        age = int(p["age"]) if p.get("age") else None
    except ValueError:
        age = None
    return GoalPlayer(
        id=p["id"],
        name=p.get("name", ""),
        team=team.get("name"),
        team_id=p.get("teamId") or team.get("id"),
        position=p.get("type"),
        age=age,
        birthdate=p.get("birthdate"),
    )
