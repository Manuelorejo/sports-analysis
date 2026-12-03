"""FotMob: player search, profile, detailed position, season stats (incl. xG/xA), league stat lists.

How the data is reached (checked Dec 2026):
* Search:        GET /api/data/search/suggest?term=...   -> plain JSON
* Player page:   GET /players/{id}                       -> HTML with a Next.js
                 `__NEXT_DATA__` JSON blob holding the full player object. (The
                 /api/data/playerData JSON endpoint needs a signed header, so we
                 read the blob the page already ships instead.)
* League lists:  GET data.fotmob.com/stats/{league}/season/{season}/{stat}.json
                 -> one stat for every player in the league, with minutes and
                 position codes. The URLs are listed on the league stats page.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

from scout.config import get_settings
from scout.positions import Group, group_from_code, group_from_key
from scout.sources.http import SourceError, fetch

SOURCE = "fotmob"
BASE = "https://www.fotmob.com"
IMAGE_URL = "https://images.fotmob.com/image_resources/playerimages/{id}.png"

_NEXT_DATA_RE = re.compile(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_STAT_URL_RE = re.compile(r"https://data\.fotmob\.com/stats/\d+/season/\d+/[a-z0-9_]+\.json")


# --------------------------------------------------------------------------- models
@dataclass
class SearchHit:
    id: int
    name: str
    team_id: int | None
    team_name: str | None
    popularity: int = 0


@dataclass
class SeasonStat:
    key: str              # FotMob's stable id, e.g. "expected_goals"
    title: str            # display title, e.g. "xG"
    group: str            # FotMob section, e.g. "Shooting"
    value: float | None   # season total (or the rate itself for % stats)
    per90: float | None
    fotmob_percentile: float | None  # FotMob's own percentile; informational only
    fmt: str              # "number" | "percent" | "fraction"


@dataclass
class PlayerProfile:
    id: int
    name: str
    birth_date: date | None
    age: int | None
    nationality: str | None
    club: str | None
    club_id: int | None
    on_loan: bool
    position_code: int | None
    position_label: str | None       # e.g. "Right Winger"
    position_short: str | None       # e.g. "RW"
    position_group: Group | None
    other_positions: list[str]
    preferred_foot: str | None
    height_cm: int | None
    shirt: int | None
    market_value_eur: int | None
    contract_end: date | None
    photo_url: str
    injury: str | None               # current injury, if any
    stats_competition: str | None    # competition the season stats cover
    stats_competition_id: int | None
    stats_season: str | None
    minutes: int | None
    stats: list[SeasonStat] = field(default_factory=list)

    def stat(self, key: str) -> SeasonStat | None:
        return next((s for s in self.stats if s.key == key), None)


# --------------------------------------------------------------------------- fetchers
def search(term: str) -> list[SearchHit]:
    cfg = get_settings()
    r = fetch(f"{BASE}/api/data/search/suggest", source=SOURCE, ttl=cfg.ttl_search,
              params={"term": term, "lang": "en"})
    return parse_search(r.json())


def get_player(player_id: int | str) -> PlayerProfile:
    cfg = get_settings()
    r = fetch(f"{BASE}/players/{player_id}", source=SOURCE, ttl=cfg.ttl_stats)
    return parse_player(extract_next_data(r.text))


def get_player_fresh(player_id: int | str) -> PlayerProfile:
    """Same as get_player but bypasses the disk cache (pool builds would store ~1 GB of HTML)."""
    r = fetch(f"{BASE}/players/{player_id}", source=SOURCE, ttl=0)
    return parse_player(extract_next_data(r.text))


def league_stat_urls(league_id: int) -> list[str]:
    """All current-season stat-list URLs advertised on a league's stats page."""
    cfg = get_settings()
    r = fetch(f"{BASE}/leagues/{league_id}/stats", source=SOURCE, ttl=cfg.ttl_stats)
    return sorted(set(_STAT_URL_RE.findall(r.text)))


def league_stat_list(url: str) -> list[dict]:
    cfg = get_settings()
    r = fetch(url, source=SOURCE, ttl=cfg.ttl_stats)
    return parse_stat_list(r.json())


# --------------------------------------------------------------------------- parsers
def parse_search(payload: list) -> list[SearchHit]:
    seen: dict[int, SearchHit] = {}
    for group in payload or []:
        for s in group.get("suggestions", []):
            if s.get("type") != "player" or s.get("isCoach"):
                continue
            pid = int(s["id"])
            if pid not in seen:
                seen[pid] = SearchHit(pid, s.get("name", ""), s.get("teamId"), s.get("teamName"),
                                      int(s.get("score") or 0))
    return sorted(seen.values(), key=lambda h: -h.popularity)


def extract_next_data(html: str) -> dict:
    m = _NEXT_DATA_RE.search(html)
    if not m:
        raise SourceError(SOURCE, "player page has no __NEXT_DATA__ (layout changed or blocked)")
    try:
        data = json.loads(m.group(1))["props"]["pageProps"]["data"]
    except (KeyError, json.JSONDecodeError) as exc:
        raise SourceError(SOURCE, f"unexpected __NEXT_DATA__ shape: {exc}") from exc
    if not data or "id" not in data:
        raise SourceError(SOURCE, "player not found")
    return data


def parse_player(d: dict) -> PlayerProfile:
    info = {i.get("title"): i for i in d.get("playerInformation") or []}

    def info_value(title: str, kind: str = "numberValue"):
        v = (info.get(title) or {}).get("value") or {}
        return v.get(kind) if kind in v else None

    birth = _parse_date((d.get("birthDate") or {}).get("utcTime"))
    contract = _parse_date((d.get("contractEnd") or {}).get("utcTime"))
    team = d.get("primaryTeam") or {}

    positions = (d.get("positionDescription") or {}).get("positions") or []
    main = next((p for p in positions if p.get("isMainPosition")), positions[0] if positions else None)
    code = int(main["position"]) if main and str(main.get("position", "")).isdigit() else None
    group = group_from_code(code) or group_from_key(((d.get("positionDescription") or {})
                                                     .get("primaryPosition") or {}).get("key"))

    foot = ((info.get("Preferred foot") or {}).get("value") or {}).get("fallback")
    country = ((info.get("Country") or {}).get("value") or {}).get("fallback")
    injury = (d.get("injuryInformation") or {}).get("name")

    # Season stats: FotMob's firstSeasonStats = first tournament of the latest season.
    seasons = d.get("statSeasons") or []
    season_name = seasons[0].get("seasonName") if seasons else None
    first_tourn = (seasons[0].get("tournaments") or [{}])[0] if seasons else {}
    stats = _parse_stats_section((d.get("firstSeasonStats") or {}).get("statsSection") or {})
    main_league = d.get("mainLeague") or {}
    minutes = next((s.get("value") for s in main_league.get("stats") or []
                    if s.get("title") == "Minutes played"), None)
    if first_tourn.get("tournamentId") != main_league.get("leagueId"):
        minutes = None  # mainLeague summary is for a different competition; don't mix them

    return PlayerProfile(
        id=int(d["id"]),
        name=d.get("name", ""),
        birth_date=birth,
        age=_int(info_value("Age")) or _age(birth),
        nationality=country,
        club=team.get("teamName"),
        club_id=team.get("teamId"),
        on_loan=bool(team.get("onLoan")),
        position_code=code,
        position_label=(main or {}).get("strPos", {}).get("label"),
        position_short=(main or {}).get("strPosShort", {}).get("label"),
        position_group=group,
        other_positions=[p["strPosShort"]["label"] for p in positions if p is not main and p.get("strPosShort")],
        preferred_foot=foot,
        height_cm=_int(info_value("Height")),
        shirt=_int(info_value("Shirt")),
        market_value_eur=_int(info_value("Market value")),
        contract_end=contract,
        photo_url=IMAGE_URL.format(id=d["id"]),
        injury=injury,
        stats_competition=first_tourn.get("name"),
        stats_competition_id=first_tourn.get("tournamentId"),
        stats_season=season_name,
        minutes=_int(minutes),
        stats=stats,
    )


def _parse_stats_section(section: dict) -> list[SeasonStat]:
    out = []
    for grp in section.get("items") or []:
        for it in grp.get("items") or []:
            out.append(SeasonStat(
                key=it.get("localizedTitleId") or it.get("title", "").lower().replace(" ", "_"),
                title=it.get("title", ""),
                group=grp.get("title", ""),
                value=_float(it.get("statValue")),
                per90=_float(it.get("per90")),
                fotmob_percentile=_float(it.get("percentileRankPer90", it.get("percentileRank"))),
                fmt=it.get("statFormat", "number"),
            ))
    return out


def parse_stat_list(payload: dict) -> list[dict]:
    """One league-wide stat list -> rows {player_id, name, team, team_id, value, sub_value, minutes, matches, positions}."""
    rows = []
    for top in payload.get("TopLists") or []:
        for e in top.get("StatList") or []:
            pid = e.get("ParticiantId") or e.get("ParticipantId")  # FotMob's own typo
            if pid is None:
                continue
            rows.append({
                "player_id": int(pid),
                "name": e.get("ParticipantName"),
                "team": e.get("TeamName"),
                "team_id": e.get("TeamId"),
                "value": _float(e.get("StatValue")),
                "sub_value": _float(e.get("SubStatValue")),
                "minutes": _int(e.get("MinutesPlayed")),
                "matches": _int(e.get("MatchesPlayed")),
                "positions": [int(p) for p in e.get("Positions") or []],
                "country": e.get("ParticipantCountryCode"),
            })
    return rows


# --------------------------------------------------------------------------- helpers
def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _age(birth: date | None, today: date | None = None) -> int | None:
    if not birth:
        return None
    today = today or date.today()
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def _int(v) -> int | None:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
