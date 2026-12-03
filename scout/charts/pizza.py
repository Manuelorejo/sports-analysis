"""Percentile pizza chart: one slice per metric, slice length = percentile vs the pool.

Why a pizza: it's the standard scouting graphic. Each slice is one metric, so a
player's "shape" (creator vs finisher vs ball-winner) reads at a glance.
"""
from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from mplsoccer import PyPizza

from scout.analytics.percentiles import MetricResult
from scout.charts.style import (CATEGORY_COLORS, GRID, INK, INK_2, SURFACE, apply_rc, fmt_value, ink_on)


def pizza_chart(results: list[MetricResult], player_name: str, subtitle: str, pool_label: str):
    """Return a matplotlib Figure. Metrics without a percentile are listed in the footer instead."""
    apply_rc()
    shown = [r for r in results if r.percentile is not None]
    missing = [r.metric.label for r in results if r.percentile is None]
    if len(shown) < 3:
        raise ValueError("need at least 3 metrics with percentiles to draw a pizza")

    params = [f"{r.metric.label}\n{fmt_value(r.value, r.metric.unit, r.metric.kind.value)}" for r in shown]
    values = [round(r.percentile) for r in shown]
    colors = [CATEGORY_COLORS[r.metric.category] for r in shown]
    value_ink = [ink_on(r.metric.category) for r in shown]

    baker = PyPizza(
        params=params,
        background_color=SURFACE,
        straight_line_color=SURFACE,     # 2px surface gap between slices
        straight_line_lw=2,
        last_circle_color=GRID,
        last_circle_lw=1,
        other_circle_lw=0,
        inner_circle_size=12,
    )
    fig, ax = baker.make_pizza(
        values,
        figsize=(7.2, 8.0),
        color_blank_space="same",
        blank_alpha=0.12,
        slice_colors=colors,
        value_colors=value_ink,
        value_bck_colors=colors,
        param_location=110,
        kwargs_slices=dict(edgecolor=SURFACE, zorder=2, linewidth=2),
        kwargs_params=dict(color=INK, fontsize=9, va="center"),
        kwargs_values=dict(color=INK, fontsize=9, zorder=3,
                           bbox=dict(edgecolor="none", boxstyle="round,pad=0.25", lw=0)),
    )

    fig.text(0.5, 0.975, player_name, ha="center", fontsize=16, weight="bold", color=INK)
    fig.text(0.5, 0.945, subtitle, ha="center", fontsize=10, color=INK_2)

    present = {r.metric.category for r in shown}
    cats = [c for c in CATEGORY_COLORS if c in present]   # fixed legend order
    fig.legend(handles=[Patch(facecolor=CATEGORY_COLORS[c], label=c.value) for c in cats],
               loc="upper center", bbox_to_anchor=(0.5, 0.93), ncol=len(cats), frameon=False,
               fontsize=9, handlelength=1.0, handleheight=1.0, labelcolor=INK_2)

    footer = f"Percentile rank {pool_label}. Per-90 unless shown as %."
    if missing:
        footer += f"\nNot enough data: {', '.join(missing)}."
    fig.text(0.5, 0.025, footer, ha="center", fontsize=8, color=INK_2)
    fig.text(0.5, 0.005, "Data: FotMob (Opta)", ha="center", fontsize=7, color=INK_2)
    return fig


def close(fig) -> None:
    plt.close(fig)
