"""Shared chart styling. Palette validated with the dataviz validator (light mode,
adjacent CVD ΔE ≥ 11.8, normal-vision ≥ 20.5). Four of the five category colours
are below 3:1 contrast on white, so every mark carries a visible text label."""
from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")  # headless: Streamlit Cloud / GitHub Actions
import matplotlib.pyplot as plt  # noqa: E402

from scout.metrics import Category  # noqa: E402

# Fixed slot per category (colour follows the category, never its rank).
CATEGORY_COLORS = {
    Category.ATTACKING: "#257de0",    # slot 1 blue
    Category.PASSING: "#f47230",      # slot 2 orange
    Category.POSSESSION: "#00b894",   # slot 3 aqua
    Category.DEFENDING: "#f2a600",    # slot 4 yellow
    Category.GOALKEEPING: "#ee7fac",  # slot 5 magenta
}
# Ink for text placed *inside* a fill: white, except dark ink on yellow.
INK_ON = {Category.DEFENDING: "#0b0b0b"}

SURFACE = "#ffffff"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
BASELINE = "#c2c2c2"
FONT = ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"]


def apply_rc() -> None:
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": FONT,
        "text.color": INK,
        "axes.labelcolor": INK_2,
        "xtick.color": INK_2,
        "ytick.color": INK,
        "axes.edgecolor": BASELINE,
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
    })


def ink_on(cat: Category) -> str:
    return INK_ON.get(cat, "#ffffff")


def to_png(fig, dpi: int = 150) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def fmt_value(value: float | None, unit: str, kind: str) -> str:
    if value is None:
        return "n/a"
    if unit == "%":
        return f"{value:.0f}%"
    if kind == "count":
        return f"{value:.2f}/90"
    return f"{value:.2f}"
