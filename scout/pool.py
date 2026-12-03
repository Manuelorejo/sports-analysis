"""Build and read the comparison pool.

Build (weekly job, never during a report):
  1. For each pool league, read FotMob's league-wide minutes list: one request
     tells us every player and their league minutes.
  2. Keep players at or above the minutes threshold.
  3. Fetch each one's player page (same parser as the report), turn the season
     stats into a per-90 / rate row and upsert it.
Resumable: players refreshed within `fresh_days` are skipped, and `max_requests`
caps a single run, so a big pool can be filled over several runs.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from scout.analytics.per90 import metric_row
from scout.config import get_settings
from scout.db import PoolRepo, PoolRow
from scout.positions import MIN_POOL_SIZE, POOL_FALLBACK, Group, pool_label
from scout.sources import fotmob
from scout.sources.http import SourceError

log = logging.getLogger(__name__)

LEAGUE_NAMES = {47: "Premier League", 87: "LaLiga", 54: "Bundesliga", 55: "Serie A", 53: "Ligue 1"}
TOP5 = {47, 87, 54, 55, 53}
MAX_CONSECUTIVE_ERRORS = 10


@dataclass
class BuildReport:
    season: str | None = None
    candidates: int = 0
    skipped_fresh: int = 0
    fetched: int = 0
    saved: int = 0
    requests: int = 0
    errors: list[str] = field(default_factory=list)
    status: str = "complete"


def leagues_label(league_ids: list[int]) -> str:
    ids = set(league_ids)
    if ids == TOP5:
        return "top-5-league"
    if len(ids) == 1:
        return LEAGUE_NAMES.get(next(iter(ids)), f"league {next(iter(ids))}")
    return f"{len(ids)}-league"


def league_minutes(league_id: int) -> list[dict]:
    urls = fotmob.league_stat_urls(league_id)
    url = next((u for u in urls if u.endswith("/mins_played.json")), None)
    if not url:
        raise SourceError("fotmob", f"no minutes list for league {league_id}")
    return fotmob.league_stat_list(url)


def build(repo: PoolRepo, league_ids: list[int] | None = None, min_minutes: int | None = None,
          max_requests: int = 2000, fresh_days: float = 6.0, batch_size: int = 25) -> BuildReport:
    cfg = get_settings()
    league_ids = league_ids or cfg.pool_leagues
    min_minutes = cfg.pool_min_minutes if min_minutes is None else min_minutes
    rep = BuildReport()

    candidates: list[tuple[int, dict]] = []
    for lg in league_ids:
        try:
            rows = league_minutes(lg)
            rep.requests += 2
        except SourceError as exc:
            rep.errors.append(f"league {lg}: {exc}")
            continue
        candidates += [(lg, r) for r in rows if (r["minutes"] or 0) >= min_minutes]
    rep.candidates = len(candidates)
    if not candidates:
        rep.status = "failed"
        return rep

    season_guess = repo.latest_season()
    since = (datetime.now(timezone.utc) - timedelta(days=fresh_days)).isoformat()
    fresh = repo.fetched_since(season_guess, since) if season_guess else set()

    run_id = None
    batch: list[PoolRow] = []
    consecutive_errors = 0
    for lg, cand in candidates:
        if cand["player_id"] in fresh:
            rep.skipped_fresh += 1
            continue
        if rep.requests >= max_requests:
            rep.status = "partial"
            break
        try:
            rep.requests += 1
            profile = fotmob.get_player_fresh(cand["player_id"])
            consecutive_errors = 0
        except SourceError as exc:
            rep.errors.append(f"{cand['name']} ({cand['player_id']}): {exc}")
            consecutive_errors += 1
            if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                rep.status = "failed"
                rep.errors.append("stopping: too many consecutive errors (blocked or site changed?)")
                break
            continue
        rep.fetched += 1
        row = to_pool_row(profile, lg, cand)
        if row is None:
            continue
        if rep.season is None:
            rep.season = row.season
            run_id = repo.start_run(row.season)
        batch.append(row)
        if len(batch) >= batch_size:
            repo.upsert(batch)
            rep.saved += len(batch)
            batch.clear()
            log.info("pool: %d saved, %d requests", rep.saved, rep.requests)
    if batch:
        repo.upsert(batch)
        rep.saved += len(batch)
    if rep.status == "complete" and rep.errors:
        rep.status = "partial"
    if run_id is not None:
        repo.finish_run(run_id, rep.status, rep.requests, rep.saved, "\n".join(rep.errors[-20:]))
    return rep


def to_pool_row(profile: fotmob.PlayerProfile, league_id: int, cand: dict) -> PoolRow | None:
    """None when the page's season stats aren't for this league (e.g. mid-season transfer)."""
    if profile.stats_competition_id != league_id or not profile.stats_season:
        log.info("skip %s: page stats are for %s, not league %s", profile.name,
                 profile.stats_competition, league_id)
        return None
    group = profile.position_group
    if group is None:
        return None
    minutes = profile.minutes or cand.get("minutes")
    if not minutes:
        return None
    return PoolRow(
        season=profile.stats_season,
        fotmob_id=profile.id,
        name=profile.name,
        club=profile.club,
        league_id=league_id,
        league_name=LEAGUE_NAMES.get(league_id, profile.stats_competition),
        position_code=profile.position_code,
        position_group=group.value,
        birth_date=profile.birth_date.isoformat() if profile.birth_date else None,
        age=profile.age,
        minutes=int(minutes),
        metrics={k: (round(v, 4) if v is not None else None) for k, v in metric_row(profile, minutes).items()},
    )


@dataclass
class LoadedPool:
    rows: list[PoolRow]
    season: str | None
    groups: list[Group]          # groups actually used (more than one if widened)

    @property
    def label(self) -> str | None:
        return pool_label(self.groups) if len(self.groups) > 1 else None


def load_pool(repo: PoolRepo, group: Group, season: str | None = None,
              league_ids: list[int] | None = None, min_minutes: int | None = None) -> LoadedPool:
    """Pool for `group`; widened with similar roles (POOL_FALLBACK) if it has < MIN_POOL_SIZE players."""
    cfg = get_settings()
    season = season or repo.latest_season()
    if not season:
        return LoadedPool([], None, [group])
    mins = cfg.pool_min_minutes if min_minutes is None else min_minutes
    leagues = league_ids or cfg.pool_leagues
    rows, groups = repo.load(season, group.value, mins, leagues), [group]
    for extra in POOL_FALLBACK.get(group, []):
        if len(rows) >= MIN_POOL_SIZE:
            break
        rows += repo.load(season, extra.value, mins, leagues)
        groups.append(extra)
    return LoadedPool(rows, season, groups)
