"""Turn a FotMob season-stats profile into one flat row of comparable numbers.

Counting stats -> per 90 minutes (value / minutes * 90). Rate stats -> as-is.
Missing stats stay None rather than becoming 0: FotMob shows a position-specific
set of stats (a winger's page has no aerial duels), and a missing value must not
be read as "zero aerials won".
"""
from __future__ import annotations

from statistics import median

from scout.metrics import CATALOG, DERIVED, Kind
from scout.sources.fotmob import PlayerProfile


def per90(total: float | None, minutes: float | None) -> float | None:
    if total is None or not minutes or minutes <= 0:
        return None
    return total / minutes * 90.0


def resolve_minutes(profile: PlayerProfile) -> int | None:
    """League minutes for the stats competition.

    The page states them directly when its summary covers the same competition;
    otherwise recover them from FotMob's own per-90 figures (total / per90 * 90),
    taking the median across stats to cancel rounding.
    """
    if profile.minutes:
        return profile.minutes
    estimates = [s.value / s.per90 * 90 for s in profile.stats
                 if s.fmt != "percent" and s.value and s.per90 and s.value >= 5]
    return round(median(estimates)) if estimates else None


def metric_row(profile: PlayerProfile, minutes: int | None = None) -> dict[str, float | None]:
    minutes = minutes if minutes is not None else resolve_minutes(profile)
    totals = {s.key: s.value for s in profile.stats}
    row: dict[str, float | None] = {}
    for key, m in CATALOG.items():
        if m.kind is Kind.RATE:
            row[key] = totals.get(key)
        elif m.kind is Kind.COUNT:
            row[key] = per90(totals.get(key), minutes)
        else:  # DERIVED ratio of two season totals
            num, den = DERIVED[key]
            n, d = totals.get(num), totals.get(den)
            row[key] = (n / d) if (n is not None and d) else None
    return row
