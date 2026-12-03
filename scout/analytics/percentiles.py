"""Percentile ranks of one player against a comparison pool.

Percentile = share of the pool the player beats, counting ties as half
("mid-rank"), on a 0-100 scale. With ties at half, a pool where everyone has 0
puts a 0 at the 50th percentile instead of the 0th or the 100th.
For lower-is-better metrics the scale is flipped, so a high percentile is always good.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from scout.metrics import CATALOG, Metric
from scout.positions import GROUP_LABELS, Group

MIN_SAMPLE = 20   # below this, a percentile is too noisy to show


@dataclass(frozen=True)
class PoolDefinition:
    group: Group
    leagues_label: str        # e.g. "top-5-league"
    min_minutes: int
    season: str
    size: int
    group_label: str | None = None   # set when the pool was widened, e.g. "attacking midfielders & wingers"

    def label(self) -> str:
        return (f"vs. {self.leagues_label} {self.group_label or GROUP_LABELS[self.group]}, "
                f"{self.min_minutes}+ mins, {_short_season(self.season)} (n={self.size})")


@dataclass
class MetricResult:
    metric: Metric
    value: float | None       # per-90 or rate
    percentile: float | None  # 0-100, already flipped for lower-is-better
    pool_median: float | None
    sample: int               # pool players with a value for this metric


def percentile_rank(value: float, sorted_values: list[float]) -> float:
    n = len(sorted_values)
    if n == 0:
        raise ValueError("empty distribution")
    below = bisect_left(sorted_values, value)
    equal = bisect_right(sorted_values, value) - below
    return 100.0 * (below + 0.5 * equal) / n


def compute(row: dict[str, float | None], metric_keys: list[str],
            pool_rows: list[dict[str, float | None]]) -> list[MetricResult]:
    out = []
    for key in metric_keys:
        m = CATALOG[key]
        dist = sorted(v for r in pool_rows if (v := r.get(key)) is not None)
        value = row.get(key)
        pct = med = None
        if dist:
            med = dist[len(dist) // 2] if len(dist) % 2 else (dist[len(dist) // 2 - 1] + dist[len(dist) // 2]) / 2
        if value is not None and len(dist) >= MIN_SAMPLE:
            pct = percentile_rank(value, dist)
            if m.lower_is_better:
                pct = 100.0 - pct
        out.append(MetricResult(m, value, None if pct is None else round(pct, 1), med, len(dist)))
    return out


def _short_season(season: str) -> str:
    # "2026/2027" -> "2026/27"
    parts = season.split("/")
    return f"{parts[0]}/{parts[1][-2:]}" if len(parts) == 2 and len(parts[1]) == 4 else season
