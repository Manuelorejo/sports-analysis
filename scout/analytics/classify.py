"""Strengths / weaknesses, decided in Python so the LLM explains numbers instead of inventing them."""
from __future__ import annotations

from dataclasses import dataclass

from scout.analytics.percentiles import MetricResult

STRENGTH_AT = 80.0
WEAKNESS_AT = 30.0


@dataclass
class Point:
    key: str
    label: str
    category: str
    value: float
    unit: str            # "/90" or "%" or "" (derived ratio)
    percentile: float
    pool_median: float | None

    def describe(self) -> str:
        v = f"{self.value:.2f}{self.unit}" if self.unit != "%" else f"{self.value:.1f}%"
        return f"{self.label}: {v} ({ordinal(round(self.percentile))} percentile)"


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def classify(results: list[MetricResult], strength_at: float = STRENGTH_AT,
             weakness_at: float = WEAKNESS_AT) -> dict[str, list[Point]]:
    strengths, weaknesses, neutral = [], [], []
    for r in results:
        if r.percentile is None or r.value is None:
            continue
        unit = r.metric.unit or ("/90" if r.metric.kind.value == "count" else "")
        p = Point(r.metric.key, r.metric.label, r.metric.category.value, r.value, unit,
                  r.percentile, r.pool_median)
        if r.metric.team_dependent:
            neutral.append(p)
        elif r.percentile >= strength_at:
            strengths.append(p)
        elif r.percentile <= weakness_at:
            weaknesses.append(p)
        else:
            neutral.append(p)
    strengths.sort(key=lambda p: -p.percentile)
    weaknesses.sort(key=lambda p: p.percentile)
    return {"strengths": strengths, "weaknesses": weaknesses, "neutral": neutral}
