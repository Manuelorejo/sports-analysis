"""Injury-history summary: totals, recurring problems and a simple availability-risk rating.

The risk rating is a transparent heuristic, not a medical model:
  * days missed over the last two seasons plus the current one:
      < 40 low | 40-119 moderate | >= 120 high
  * bumped up one level if the same soft-tissue area (hamstring, groin, calf...)
    has gone 3+ times in the last three seasons. Repeat muscle injuries are the
    pattern clubs worry about most, because they tend to recur.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from scout.sources.transfermarkt import Injury

# Checked in order: specific body parts first, generic "muscle/strain" words last,
# so "groin strain" is groin, not generic muscle.
AREAS = {
    "hamstring": ["hamstring"],
    "groin/adductor": ["groin", "adductor", "pubalgia", "pubic"],
    "calf/achilles": ["calf", "achilles"],
    "knee": ["knee", "cruciate", "meniscus"],
    "ankle/foot": ["ankle", "foot", "toe", "metatarsal"],
    "back/hip": ["back", "hip", "lumbar"],
    "head": ["concussion", "head"],
    "illness": ["illness", "flu", "virus", "cold", "covid", "infection", "stomach", "fever"],
    "thigh/muscle": ["muscle", "thigh", "quadriceps", "muscular", "strain", "fibre", "fiber", "tear"],
}
SOFT_TISSUE = {"hamstring", "thigh/muscle", "groin/adductor", "calf/achilles"}
LEVELS = ["low", "moderate", "high"]


@dataclass
class InjurySummary:
    available: bool
    count: int = 0
    total_days: int = 0
    total_games: int = 0
    recent_days: int = 0            # current season + previous two
    recent_games: int = 0
    recent_seasons: list[str] = field(default_factory=list)
    by_area: dict[str, int] = field(default_factory=dict)
    recurring: list[str] = field(default_factory=list)   # areas with 3+ recent occurrences
    current: str | None = None      # current injury description, if any
    risk: str | None = None         # low | moderate | high
    risk_reason: str = ""

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


def area_of(injury_name: str) -> str:
    s = injury_name.lower()
    for area, words in AREAS.items():
        if any(w in s for w in words):
            return area
    return "other"


def season_code(d: date) -> str:
    """Transfermarkt season label for a date: July onwards belongs to the next season."""
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start % 100:02d}/{(start + 1) % 100:02d}"


def recent_season_codes(today: date, n: int = 3) -> list[str]:
    start = today.year if today.month >= 7 else today.year - 1
    return [f"{(start - i) % 100:02d}/{(start - i + 1) % 100:02d}" for i in range(n)]


def summarize(injuries: list[Injury] | None, today: date | None = None,
              current_from_profile: str | None = None) -> InjurySummary:
    if injuries is None:
        return InjurySummary(available=False, current=current_from_profile)
    today = today or date.today()
    recent = recent_season_codes(today)
    recent_inj = [i for i in injuries if i.season in recent]

    areas_recent = Counter(area_of(i.injury) for i in recent_inj)
    recurring = sorted(a for a, n in areas_recent.items() if n >= 3 and a not in ("other", "illness"))

    current = current_from_profile
    for i in injuries:
        if i.start and i.start <= today and (i.end is None or i.end >= today):
            current = i.injury
            break

    recent_days = sum(i.days or 0 for i in recent_inj)
    level = 0 if recent_days < 40 else 1 if recent_days < 120 else 2
    reason = f"{recent_days} days missed across {', '.join(recent)}"
    soft = [a for a in recurring if a in SOFT_TISSUE]
    if soft and level < 2:
        level += 1
        reason += f"; recurring {', '.join(soft)} problems"

    return InjurySummary(
        available=True,
        count=len(injuries),
        total_days=sum(i.days or 0 for i in injuries),
        total_games=sum(i.games_missed or 0 for i in injuries),
        recent_days=recent_days,
        recent_games=sum(i.games_missed or 0 for i in recent_inj),
        recent_seasons=recent,
        by_area=dict(Counter(area_of(i.injury) for i in injuries).most_common()),
        recurring=recurring,
        current=current,
        risk=LEVELS[level],
        risk_reason=reason,
    )
