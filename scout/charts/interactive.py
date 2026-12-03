"""Plotly percentile bars for the Streamlit app: same encoding as the static bars, plus hover detail."""
from __future__ import annotations

import plotly.graph_objects as go

from scout.analytics.percentiles import MetricResult
from scout.charts.style import BASELINE, CATEGORY_COLORS, FONT, GRID, INK, INK_2, fmt_value
from scout.metrics import Category


def category_bars_plotly(results: list[MetricResult], category: Category, pool_label: str) -> go.Figure | None:
    rows = sorted((r for r in results if r.metric.category is category and r.percentile is not None),
                  key=lambda r: r.percentile)
    if not rows:
        return None
    color = CATEGORY_COLORS[category]
    unit = lambda r: r.metric.unit or ("/90" if r.metric.kind.value == "count" else "")  # noqa: E731
    labels = [f"{r.percentile:.0f} · {fmt_value(r.value, r.metric.unit, r.metric.kind.value)}" for r in rows]
    hover = [
        f"<b>{r.metric.label}</b><br>{fmt_value(r.value, r.metric.unit, r.metric.kind.value)}"
        f"<br>{r.percentile:.0f}th percentile"
        + (f"<br>Pool median: {r.pool_median:.2f}{unit(r)}" if r.pool_median is not None else "")
        + (f"<br>Pool size with data: {r.sample}")
        + ("<br><i>Lower is better (scale flipped)</i>" if r.metric.lower_is_better else "")
        + ("<br><i>Mostly reflects the team</i>" if r.metric.team_dependent else "")
        for r in rows
    ]
    fig = go.Figure(go.Bar(
        x=[r.percentile for r in rows], y=[r.metric.label for r in rows], orientation="h",
        marker=dict(color=color, line=dict(width=0)), width=0.55,
        text=labels, textposition="outside", textfont=dict(color=INK, size=12), cliponaxis=False,
        hovertext=hover, hoverinfo="text",
    ))
    fig.add_vline(x=50, line=dict(color=BASELINE, width=1, dash="dash"))
    fig.update_layout(
        height=70 + 38 * len(rows), margin=dict(l=10, r=90, t=10, b=40),
        font=dict(family=", ".join(FONT), color=INK), plot_bgcolor="#ffffff", paper_bgcolor="#ffffff",
        xaxis=dict(range=[0, 100], tickvals=[0, 25, 50, 75, 100], gridcolor=GRID, zeroline=False,
                   title=dict(text="Percentile (dashed = pool median)", font=dict(size=11, color=INK_2))),
        yaxis=dict(showgrid=False, tickfont=dict(size=12)),
        hoverlabel=dict(bgcolor="#ffffff", font=dict(color=INK)),
        showlegend=False,
    )
    return fig
