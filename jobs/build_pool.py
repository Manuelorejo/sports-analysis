"""Weekly job: (re)build the percentile comparison pool. Run by GitHub Actions.

    python -m jobs.build_pool                       # all configured leagues
    python -m jobs.build_pool --leagues 47 --max-requests 40   # small trial
"""
from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter

from scout.db import get_pool_repo, using_supabase
from scout.pool import build


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--leagues", type=int, nargs="*", help="FotMob league ids (default: config)")
    ap.add_argument("--min-minutes", type=int)
    ap.add_argument("--max-requests", type=int, default=2000)
    ap.add_argument("--fresh-days", type=float, default=6.0, help="skip players refreshed this recently")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    repo = get_pool_repo()
    print(f"storage: {'Supabase' if using_supabase() else 'local SQLite (.cache/pool.sqlite)'}")
    rep = build(repo, a.leagues, a.min_minutes, a.max_requests, a.fresh_days)
    print(f"status={rep.status} season={rep.season} candidates={rep.candidates} skipped_fresh={rep.skipped_fresh} "
          f"fetched={rep.fetched} saved={rep.saved} requests={rep.requests} errors={len(rep.errors)}")
    for e in rep.errors[:10]:
        print("  error:", e)
    if rep.season:
        rows = repo.load(rep.season)
        print("pool size by group:", dict(sorted(Counter(r.position_group for r in rows).items())))
    return 1 if rep.status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
