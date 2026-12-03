"""Pick today's young player.

Rules (all in config):
* plays in one of the newsletter leagues (default: the pool leagues) and has at least
  `newsletter_min_minutes` league minutes this season;
* is `newsletter_max_age` or younger on the issue date;
* has never been featured (newsletter_issues.fotmob_id is UNIQUE);
* has something to write about: at least two position-relevant metrics at the 75th
  percentile or better. A newsletter about "what makes them special" needs a hook.

The order is a shuffle seeded by the issue date, so the preview page and the 07:00
send job pick the same player as long as nothing else changed in between.

Why 450 minutes and not the pool's 900: by mid-season only ~30 under-21s in the top
five leagues have 900 minutes, which would run out in a month. 450 minutes (about five
full games) is enough to show what a player does, and the email says when the sample
is small. Percentiles are still computed against the 900-minute pool.
"""
from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from datetime import date
from typing import Callable

from scout.analytics.per90 import resolve_minutes
from scout.analytics.percentiles import MetricResult
from scout.cache import cached_json
from scout.config import get_settings
from scout.db import PoolRepo, get_pool_repo
from scout.newsletter.store import NewsletterStore
from scout.pool import league_minutes
from scout.report import Report, add_percentiles
from scout.sources import fotmob
from scout.sources.http import SourceError
from scout.store import PlayerIds

log = logging.getLogger(__name__)
STANDOUT_AT = 75
MIN_STANDOUTS = 2
MAX_STANDOUTS = 3
BIRTH_TTL = 365 * 24 * 3600     # birth dates don't change


class NoCandidate(RuntimeError):
    pass


@dataclass
class Pick:
    report: Report
    standouts: list[MetricResult]
    tried: int            # profiles fetched to find him


def age_on(birth: date, d: date) -> int:
    return d.year - birth.year - ((d.month, d.day) < (birth.month, birth.day))


def candidate_ids(leagues: list[int], min_minutes: int, exclude: set[int],
                  minutes_for: Callable[[int], list[dict]] = league_minutes) -> list[int]:
    ids: set[int] = set()
    for lg in leagues:
        try:
            rows = minutes_for(lg)
        except SourceError as exc:          # one league down shouldn't stop the issue
            log.warning("minutes list for league %s unavailable: %s", lg, exc)
            continue
        ids |= {int(r["player_id"]) for r in rows if (r.get("minutes") or 0) >= min_minutes}
    return sorted(ids - exclude)


def standouts(results: list[MetricResult]) -> list[MetricResult]:
    """Best position-relevant metrics, spread across categories where possible."""
    good = sorted((r for r in results if r.percentile is not None and r.percentile >= STANDOUT_AT
                   and not r.metric.team_dependent), key=lambda r: -r.percentile)
    picked, cats = [], set()
    for r in good:                                   # first pass: one per category
        if r.metric.category not in cats:
            picked.append(r)
            cats.add(r.metric.category)
    picked += [r for r in good if r not in picked]   # then fill with the next best
    return sorted(picked[:MAX_STANDOUTS], key=lambda r: -r.percentile)


def pick_player(issue_date: date, store: NewsletterStore, *, repo: PoolRepo | None = None,
                get_player: Callable[[int], fotmob.PlayerProfile] = fotmob.get_player,
                minutes_for: Callable[[int], list[dict]] = league_minutes) -> Pick:
    cfg = get_settings()
    repo = repo or get_pool_repo()
    leagues = cfg.newsletter_leagues or cfg.pool_leagues
    ids = candidate_ids(leagues, cfg.newsletter_min_minutes, store.featured_ids(), minutes_for)
    if not ids:
        raise NoCandidate("no unfeatured players with enough minutes in the newsletter leagues")
    random.Random(issue_date.isoformat()).shuffle(ids)

    # Birth dates we already know (pool rows), so most too-old players cost no request.
    season = repo.latest_season()
    known = {r.fotmob_id: r.birth_date for r in repo.load(season)} if season else {}

    fetched = 0

    def fetch_profile(pid: int) -> fotmob.PlayerProfile:
        nonlocal fetched
        fetched += 1
        return get_player(pid)

    for pid in ids:
        if fetched >= cfg.newsletter_max_profile_fetches:
            break
        profile: dict = {}

        def _birth() -> str | None:
            profile["p"] = fetch_profile(pid)
            b = profile["p"].birth_date
            return b.isoformat() if b else None

        try:
            birth = known.get(pid) or cached_json(f"fotmob:birth:{pid}", "fotmob", BIRTH_TTL, _birth)
            if not birth or age_on(date.fromisoformat(birth), issue_date) > cfg.newsletter_max_age:
                continue
            if "p" not in profile:
                profile["p"] = fetch_profile(pid)
        except SourceError as exc:
            log.warning("skipping %s: %s", pid, exc)
            continue

        p = profile["p"]
        if p.position_group is None or not p.stats or p.stats_competition_id not in leagues:
            continue
        ids_ = PlayerIds(p.id, p.name, p.club, p.birth_date.isoformat() if p.birth_date else None,
                         p.position_group.value)
        rep = Report(p, ids_, resolve_minutes(p), [], None)
        if (rep.minutes or 0) < cfg.newsletter_min_minutes:
            continue
        add_percentiles(rep, repo)
        best = standouts(rep.pizza)
        if "percentiles" in rep.errors or len(best) < MIN_STANDOUTS:
            log.info("%s: not enough standout numbers, next", p.name)
            continue
        log.info("picked %s after %d profile fetches", p.name, fetched)
        return Pick(rep, best, fetched)
    raise NoCandidate(f"no eligible player found after {fetched} profile fetches "
                      f"({len(ids)} unfeatured candidates)")

