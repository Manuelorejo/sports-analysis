"""Single-panel percentile bars for the newsletter: the player's position metrics.

Kept deliberately simple for an email (one image, readable at 560px wide):
sorted best first, coloured by category (legend on top), each bar labelled with
percentile and value, the standout metrics in bold. Dashed line = pool median.
"""
from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from scout.analytics.percentiles import MetricResult
from scout.charts.bars import ORDER
from scout.charts.style import BASELINE, CATEGORY_COLORS, GRID, INK, INK_2, apply_rc, fmt_value


def profile_bars(results: list[MetricResult], player_name: str, pool_label: str,
                 highlight: set[str] | None = None):
    apply_rc()
    rows = sorted((r for r in results if r.percentile is not None), key=lambda r: r.percentile)
    if not rows:
        raise ValueError("no metrics with percentiles to plot")
    highlight = highlight or set()

    fig, ax = plt.subplots(figsize=(6.4, 0.34 * len(rows) + 1.6))
    y = list(range(len(rows)))
    ax.barh(y, [r.percentile for r in rows], height=0.6, linewidth=0, zorder=2,
            color=[CATEGORY_COLORS[r.metric.category] for r in rows])
    for i, r in enumerate(rows):
        bold = r.metric.key in highlight
        ax.text(min(r.percentile, 100) + 1.5, i,
                f"{r.percentile:.0f}  ·  {fmt_value(r.value, r.metric.unit, r.metric.kind.value)}",
                va="center", fontsize=8.5, color=INK, weight="bold" if bold else "normal", zorder=3)
    ax.set_yticks(y, [r.metric.label for r in rows], fontsize=9)
    for lbl, r in zip(ax.get_yticklabels(), rows):
        if r.metric.key in highlight:
            lbl.set_fontweight("bold")
    ax.set_xlim(0, 128)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.tick_params(axis="both", length=0, labelsize=8)
    ax.axvline(50, color=BASELINE, lw=1, ls=(0, (3, 3)), zorder=1)
    ax.grid(axis="x", color=GRID, lw=0.6, zorder=0)
    ax.set_axisbelow(True)
    for s in ("top", "right", "bottom"):
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.set_xlabel("Percentile (dashed line = pool median)", fontsize=8, color=INK_2)

    cats = [c for c in ORDER if any(r.metric.category is c for r in rows)]
    if len(cats) > 1:
        ax.legend(handles=[Patch(color=CATEGORY_COLORS[c], label=c.value) for c in cats],
                  loc="lower left", bbox_to_anchor=(0, 1.0), ncol=len(cats), frameon=False,
                  fontsize=8, handlelength=1, handleheight=1, borderaxespad=0.3)
    fig.suptitle(player_name, x=0.02, ha="left", fontsize=14, weight="bold", color=INK)
    fig.text(0.02, 0.01, f"{pool_label}. Labels: percentile · value. Data: FotMob (Opta)",
             fontsize=7.5, color=INK_2)
    fig.tight_layout(rect=(0, 0.03, 1, 0.95))
    return fig
