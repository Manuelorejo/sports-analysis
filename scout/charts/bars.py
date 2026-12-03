"""Category bar charts: one small panel per stat category, horizontal percentile bars.

Bars share one 0-100 percentile axis so categories are comparable; the dashed
line at 50 is the pool median. Each bar is labelled with percentile and raw value.
"""
from __future__ import annotations

import matplotlib.pyplot as plt

from scout.analytics.percentiles import MetricResult
from scout.charts.style import (BASELINE, CATEGORY_COLORS, GRID, INK, INK_2, apply_rc, fmt_value)
from scout.metrics import Category

ORDER = [Category.ATTACKING, Category.PASSING, Category.POSSESSION, Category.DEFENDING, Category.GOALKEEPING]


def category_bars(results: list[MetricResult], player_name: str, pool_label: str,
                  categories: list[Category] | None = None):
    apply_rc()
    by_cat: dict[Category, list[MetricResult]] = {}
    for r in results:
        if r.percentile is not None:
            by_cat.setdefault(r.metric.category, []).append(r)
    cats = [c for c in (categories or ORDER) if by_cat.get(c)]
    if not cats:
        raise ValueError("no metrics with percentiles to plot")

    heights = [max(len(by_cat[c]), 2) * 0.42 + 0.7 for c in cats]
    fig, axes = plt.subplots(len(cats), 1, figsize=(7.2, sum(heights) + 1.0),
                             gridspec_kw={"height_ratios": heights}, squeeze=False)
    for ax, cat in zip(axes[:, 0], cats):
        rows = sorted(by_cat[cat], key=lambda r: r.percentile)
        y = range(len(rows))
        ax.barh(list(y), [r.percentile for r in rows], height=0.55, color=CATEGORY_COLORS[cat], linewidth=0, zorder=2)
        for i, r in enumerate(rows):
            ax.text(min(r.percentile, 100) + 1.5, i,
                    f"{r.percentile:.0f}  ·  {fmt_value(r.value, r.metric.unit, r.metric.kind.value)}",
                    va="center", fontsize=8.5, color=INK, zorder=3)
        ax.set_yticks(list(y), [r.metric.label for r in rows], fontsize=9)
        ax.set_xlim(0, 125)
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.tick_params(axis="x", labelsize=8, length=0)
        ax.tick_params(axis="y", length=0)
        ax.axvline(50, color=BASELINE, lw=1, ls=(0, (3, 3)), zorder=1)
        ax.grid(axis="x", color=GRID, lw=0.6, zorder=0)
        ax.set_axisbelow(True)
        for s in ("top", "right", "bottom"):
            ax.spines[s].set_visible(False)
        ax.spines["left"].set_color(BASELINE)
        ax.set_title(cat.value, loc="left", fontsize=11, weight="bold", color=INK, pad=6)

    axes[-1, 0].set_xlabel("Percentile (dashed line = pool median)", fontsize=8, color=INK_2)
    fig.suptitle(player_name, x=0.02, ha="left", fontsize=15, weight="bold", color=INK)
    fig.text(0.02, 0.005, f"{pool_label}. Labels: percentile · value. Data: FotMob (Opta)",
             fontsize=8, color=INK_2)
    fig.tight_layout(rect=(0, 0.02, 1, 0.97))
    return fig
