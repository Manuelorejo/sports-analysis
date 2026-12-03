"""Resolve a player, compare against the stored pool, print strengths/weaknesses, save charts.

    python -m scripts.chart_demo "Lamine Yamal" "Rodri"
"""
from __future__ import annotations

import argparse
from pathlib import Path

from scout.analytics.classify import classify
from scout.analytics.per90 import metric_row, resolve_minutes
from scout.analytics.percentiles import PoolDefinition, compute
from scout.charts.bars import category_bars
from scout.charts.pizza import pizza_chart
from scout.charts.style import to_png
from scout.config import get_settings
from scout.db import get_id_store, get_pool_repo
from scout.metrics import CATALOG, POSITION_METRICS
from scout.pool import leagues_label, load_pool
from scout.resolver import Resolver


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="+")
    a = ap.parse_args()
    cfg = get_settings()
    out = cfg.cache_dir / "charts"
    out.mkdir(parents=True, exist_ok=True)
    repo, resolver = get_pool_repo(), Resolver(get_id_store(), use_goal_api=False)

    for name in a.names:
        res = resolver.resolve(name)
        if res.status != "resolved":
            print(name, "->", res.status, [c.name for c in res.candidates], res.warnings)
            continue
        p = res.profile
        loaded = load_pool(repo, p.position_group)
        pool = [r.metrics for r in loaded.rows if r.fotmob_id != p.id] + [metric_row(p)]
        define = PoolDefinition(p.position_group, leagues_label(cfg.pool_leagues), cfg.pool_min_minutes,
                                loaded.season or p.stats_season or "?", len(pool), loaded.label)
        row = metric_row(p)
        pizza_res = compute(row, POSITION_METRICS[p.position_group], pool)
        all_res = [r for r in compute(row, list(CATALOG), pool) if r.metric.category.value != "Goalkeeping"
                   or p.position_group.value == "GK"]
        sub = f"{p.position_label} · {p.club} · age {p.age} · {resolve_minutes(p)} {p.stats_competition} mins"

        slug = name.lower().replace(" ", "_")
        Path(out / f"{slug}_pizza.png").write_bytes(to_png(pizza_chart(pizza_res, p.name, sub, define.label())))
        Path(out / f"{slug}_bars.png").write_bytes(to_png(category_bars(all_res, p.name, define.label())))
        cls = classify(all_res)
        print(f"\n=== {p.name} ({p.position_group.value}) {define.label()}")
        print("strengths: ", *[f"\n  + {pt.describe()}" for pt in cls["strengths"]])
        print("weaknesses:", *[f"\n  - {pt.describe()}" for pt in cls["weaknesses"]])
        print("charts:", out / f"{slug}_pizza.png", out / f"{slug}_bars.png")


if __name__ == "__main__":
    main()
