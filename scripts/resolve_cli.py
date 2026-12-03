"""Resolve players from the command line and print what each source returned.

    python -m scripts.resolve_cli "Lamine Yamal" "Bukayo Saka" "Rodri" "Florian Wirtz"
    python -m scripts.resolve_cli --club Arsenal "Gabriel"
"""
from __future__ import annotations

import argparse
import logging

from scout.config import get_settings
from scout.resolver import Resolver
from scout.sources import goal_api, transfermarkt
from scout.sources.http import SourceError
from scout.store import SqliteIdStore


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="+")
    ap.add_argument("--club")
    ap.add_argument("--no-goal", action="store_true", help="skip GOAL API lookups")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO if a.v else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    store = SqliteIdStore(get_settings().cache_dir / "ids.sqlite")
    r = Resolver(store, use_goal_api=not a.no_goal)
    for name in a.names:
        print(f"\n=== {name}")
        res = r.resolve(name, club_hint=a.club)
        print("status:", res.status)
        for w in res.warnings:
            print("warning:", w)
        if res.status == "ambiguous":
            for c in res.candidates:
                print(f"  ? {c.name} ({c.club}) score={c.score} fotmob_id={c.fotmob_id}")
            continue
        if res.status != "resolved":
            continue
        p, ids = res.profile, res.ids
        print(f"profile: {p.name} | {p.age}y | {p.nationality} | {p.club} | {p.position_short} -> {p.position_group.value if p.position_group else None}"
              f" | foot={p.preferred_foot} | {p.height_cm}cm | value=EUR {p.market_value_eur:,} | contract={p.contract_end}")
        print(f"stats: {p.stats_competition} {p.stats_season}, {p.minutes} mins, {len(p.stats)} metrics;"
              f" xG={getattr(p.stat('expected_goals'), 'value', None)} xA={getattr(p.stat('expected_assists'), 'value', None)}")
        print(f"ids: fotmob={ids.fotmob_id} tm={ids.tm_id} goal={ids.goal_id}")
        if ids.tm_id:
            try:
                inj = transfermarkt.injuries(ids.tm_id, ids.tm_slug or "player")
                print(f"injuries: {len(inj)} records, {sum(i.days or 0 for i in inj)} days total; latest: {inj[0] if inj else None}")
            except SourceError as exc:
                print("injuries unavailable:", exc)
    if goal_api.quota.remaining is not None:
        print(f"\nGOAL API quota left today: {goal_api.quota.remaining}/{goal_api.quota.limit}")


if __name__ == "__main__":
    main()
