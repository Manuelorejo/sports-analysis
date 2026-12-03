"""Copy the local SQLite pool and id mappings into Supabase (one-off, safe to re-run: upserts).

    python -m scripts.push_local_to_supabase
"""
from __future__ import annotations

import json

from scout.config import get_settings
from scout.db import SqlitePoolRepo, SupabasePoolRepo, supabase_client
from scout.store import PlayerIds, SupabaseIdStore


def main() -> None:
    client = supabase_client()
    if client is None:
        raise SystemExit("Supabase is not configured (SUPABASE_URL / SUPABASE_SECRET_KEY)")
    cache = get_settings().cache_dir

    local = SqlitePoolRepo(cache / "pool.sqlite")
    remote = SupabasePoolRepo(client)
    season = local.latest_season()
    rows = local.load(season) if season else []
    for i in range(0, len(rows), 200):
        remote.upsert(rows[i:i + 200])
    print(f"pool: pushed {len(rows)} rows for {season}")

    ids_path = cache / "ids.sqlite"
    if ids_path.exists():
        from scout.store import SqliteIdStore
        src, dst = SqliteIdStore(ids_path), SupabaseIdStore(client)
        n = 0
        for (data,) in src.db.execute("SELECT data FROM player_ids"):
            dst.save(PlayerIds(**json.loads(data)))
            n += 1
        a = 0
        for q, fid in src.db.execute("SELECT query, fotmob_id FROM player_aliases"):
            dst.save_alias(q, fid)
            a += 1
        print(f"ids: pushed {n} players, {a} aliases")


if __name__ == "__main__":
    main()
