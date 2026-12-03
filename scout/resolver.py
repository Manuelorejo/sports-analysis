"""Resolve a free-text player name to one player across FotMob, Transfermarkt and GOAL API.

FotMob is the anchor: the user's query is matched against FotMob search, and once
a FotMob player is chosen, its profile (club, age) is used to pick the right
Transfermarkt / GOAL API record. If the FotMob match itself is ambiguous (e.g.
"Martinez"), the caller gets a candidate list to show the user instead of a guess.
Mappings are saved so the next lookup costs no searches.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date

from rapidfuzz import fuzz
from unidecode import unidecode

from scout.sources import fotmob, goal_api, transfermarkt
from scout.sources.http import SourceError
from scout.store import IdStore, PlayerIds

log = logging.getLogger(__name__)

MIN_NAME_SCORE = 70        # below this a search hit isn't considered at all
AMBIGUITY_MARGIN = 10      # runner-up within this many points of the leader -> ask the user
POPULARITY_WEIGHT = 20     # max bonus from FotMob's popularity score (0..~1100 above 300000)
CLUB_HINT_BONUS = 25
SECONDARY_MIN_SCORE = 75   # min score to accept a Transfermarkt / GOAL API match
REFRESH_AFTER_DAYS = 30    # re-check secondary ids (transfers happen)

_CLUB_NOISE = re.compile(r"\b(fc|cf|afc|ac|sc|ssc|as|ss|sv|vfb|vfl|tsg|rc|rcd|cd|ud|sl|club|de|calcio|1\.)\b")


@dataclass
class Candidate:
    fotmob_id: int
    name: str
    club: str | None
    score: float


@dataclass
class Resolution:
    status: str                              # "resolved" | "ambiguous" | "not_found"
    ids: PlayerIds | None = None
    profile: fotmob.PlayerProfile | None = None
    candidates: list[Candidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- scoring (pure)
def norm_name(s: str | None) -> str:
    return " ".join(unidecode(s or "").lower().replace("-", " ").replace(".", " ").split())


def norm_club(s: str | None) -> str:
    return " ".join(_CLUB_NOISE.sub(" ", norm_name(s)).split())


def name_score(query: str, name: str) -> float:
    return float(fuzz.WRatio(norm_name(query), norm_name(name)))


def club_score(a: str | None, b: str | None) -> float:
    a, b = norm_club(a), norm_club(b)
    if not a or not b:
        return 0.0
    return float(fuzz.token_set_ratio(a, b))


def rank_fotmob_hits(query: str, hits: list[fotmob.SearchHit], club_hint: str | None = None) -> list[Candidate]:
    out = []
    for h in hits:
        ns = name_score(query, h.name)
        if ns < MIN_NAME_SCORE:
            continue
        pop = max(0, h.popularity - 300_000)
        score = ns + POPULARITY_WEIGHT * min(pop, 1100) / 1100
        if club_hint and club_score(club_hint, h.team_name) >= 80:
            score += CLUB_HINT_BONUS
        out.append(Candidate(h.id, h.name, h.team_name, round(score, 1)))
    return sorted(out, key=lambda c: -c.score)


def is_ambiguous(ranked: list[Candidate]) -> bool:
    return len(ranked) > 1 and ranked[0].score - ranked[1].score < AMBIGUITY_MARGIN


def _age_points(age_a: int | None, age_b: int | None) -> float:
    if age_a is None or age_b is None:
        return 0.0
    diff = abs(age_a - age_b)
    return 15.0 if diff == 0 else 8.0 if diff == 1 else -30.0


def score_secondary(profile: fotmob.PlayerProfile, name: str, club: str | None, age: int | None) -> float:
    """0..100-ish: name 60%, club 40%, then +/- for age. Used for TM and GOAL API candidates."""
    s = 0.6 * name_score(profile.name, name) + 0.4 * club_score(profile.club, club)
    return s + _age_points(profile.age, age)


def best_tm_match(profile: fotmob.PlayerProfile, hits: list[transfermarkt.TMSearchHit]):
    scored = sorted(((score_secondary(profile, h.name, h.club, h.age), h) for h in hits), key=lambda x: -x[0])
    if scored and scored[0][0] >= SECONDARY_MIN_SCORE:
        return scored[0][1]
    return None


def best_goal_match(profile: fotmob.PlayerProfile, hits: list[goal_api.GoalPlayer]):
    # GOAL API keeps national-team appearances as separate "players" on the country's team.
    club_hits = [h for h in hits if norm_name(h.team) != norm_name(profile.nationality)]
    scored = sorted(((score_secondary(profile, h.name, h.team, h.age), h) for h in club_hits), key=lambda x: -x[0])
    if scored and scored[0][0] >= SECONDARY_MIN_SCORE:
        return scored[0][1]
    return None


# --------------------------------------------------------------------------- orchestration
class Resolver:
    def __init__(self, store: IdStore, *, use_goal_api: bool = True):
        self.store = store
        self.use_goal_api = use_goal_api

    def resolve(self, query: str, club_hint: str | None = None) -> Resolution:
        warnings: list[str] = []

        known = self.store.alias(query) if not club_hint else None
        if known:
            return self.resolve_id(known, query=query)

        try:
            hits = fotmob.search(query)
        except SourceError as exc:
            return Resolution("not_found", warnings=[f"Player search unavailable: {exc}"])
        ranked = rank_fotmob_hits(query, hits, club_hint)
        if not ranked:
            return Resolution("not_found", warnings=[f"No player matching '{query}' found."])
        if is_ambiguous(ranked):
            return Resolution("ambiguous", candidates=ranked[:6], warnings=warnings)
        return self.resolve_id(ranked[0].fotmob_id, query=query)

    def resolve_id(self, fotmob_id: int, *, query: str | None = None, confirmed: bool = False) -> Resolution:
        """Use when the FotMob id is known (alias hit, or the user picked a candidate)."""
        warnings: list[str] = []
        try:
            profile = fotmob.get_player(fotmob_id)
        except SourceError as exc:
            return Resolution("not_found", warnings=[f"Player profile unavailable: {exc}"])

        ids = self.store.get(fotmob_id)
        # No Transfermarkt link usually means the search was blocked or failed last time
        # (one bad moment shouldn't cost the injury section for 30 days), so try again.
        stale = (ids is None or ids.age_days() > REFRESH_AFTER_DAYS
                 or norm_club(ids.club) != norm_club(profile.club) or ids.tm_id is None)
        if stale:
            ids = self._link_secondary(profile, previous=ids, warnings=warnings)
        if confirmed:
            ids.confirmed = True
        self.store.save(ids)
        if query:
            self.store.save_alias(query, fotmob_id)
        return Resolution("resolved", ids=ids, profile=profile, warnings=warnings)

    def _link_secondary(self, profile: fotmob.PlayerProfile, previous: PlayerIds | None,
                        warnings: list[str]) -> PlayerIds:
        ids = PlayerIds(
            fotmob_id=profile.id,
            name=profile.name,
            club=profile.club,
            birth_date=profile.birth_date.isoformat() if isinstance(profile.birth_date, date) else None,
            position_group=profile.position_group.value if profile.position_group else None,
            confirmed=bool(previous and previous.confirmed),
        )
        # Transfermarkt
        try:
            tm = best_tm_match(profile, transfermarkt.search(profile.name))
            if tm:
                ids.tm_id, ids.tm_slug = tm.id, tm.slug
            else:
                warnings.append("Could not confidently match this player on Transfermarkt.")
        except SourceError as exc:
            warnings.append(f"Transfermarkt unavailable: {exc}")
            if previous:
                ids.tm_id, ids.tm_slug = previous.tm_id, previous.tm_slug
        # GOAL API (optional cross-reference)
        if self.use_goal_api:
            try:
                g = best_goal_match(profile, goal_api.search_players(profile.name))
                ids.goal_id = g.id if g else None
            except SourceError as exc:
                log.info("GOAL API skipped: %s", exc)
                if previous:
                    ids.goal_id = previous.goal_id
        return ids
