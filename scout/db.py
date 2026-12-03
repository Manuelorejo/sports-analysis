"""Storage: Supabase when SUPABASE_URL/SUPABASE_KEY are set, local SQLite otherwise.

Both backends expose the same methods, so jobs and the app don't care which one
is active. Local SQLite lives in .cache/ and is meant for development/tests.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from scout.config import get_settings

PAGE = 1000  # Supabase returns at most 1000 rows per request


@dataclass
class PoolRow:
    season: str
    fotmob_id: int
    name: str
    club: str | None
    league_id: int
    league_name: str | None
    position_code: int | None
    position_group: str
    birth_date: str | None
    age: int | None
    minutes: int
    metrics: dict[str, float | None]
    fetched_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class PoolRepo(Protocol):
    def upsert(self, rows: list[PoolRow]) -> None: ...
    def load(self, season: str, group: str | None = None, min_minutes: int = 0,
             league_ids: list[int] | None = None) -> list[PoolRow]: ...
    def fetched_since(self, season: str, since_iso: str) -> set[int]: ...
    def latest_season(self) -> str | None: ...
    def start_run(self, season: str) -> int: ...
    def finish_run(self, run_id: int, status: str, requests: int, players: int, notes: str = "") -> None: ...


@lru_cache(maxsize=1)
def supabase_client():
    cfg = get_settings()
    if not (cfg.supabase_url and cfg.supabase_key):
        return None
    from supabase import create_client  # noqa: PLC0415

    return create_client(cfg.supabase_url, cfg.supabase_key)


def using_supabase() -> bool:
    return supabase_client() is not None


# --------------------------------------------------------------------------- Supabase
class SupabasePoolRepo:
    def __init__(self, client):
        self.c = client

    def upsert(self, rows: list[PoolRow]) -> None:
        if rows:
            self.c.table("pool_players").upsert([asdict(r) for r in rows]).execute()

    def load(self, season, group=None, min_minutes=0, league_ids=None) -> list[PoolRow]:
        out, start = [], 0
        while True:
            q = self.c.table("pool_players").select("*").eq("season", season).gte("minutes", min_minutes)
            if group:
                q = q.eq("position_group", group)
            if league_ids:
                q = q.in_("league_id", league_ids)
            data = q.order("fotmob_id").range(start, start + PAGE - 1).execute().data
            out += [PoolRow(**r) for r in data]
            if len(data) < PAGE:
                return out
            start += PAGE

    def fetched_since(self, season, since_iso) -> set[int]:
        out, start = set(), 0
        while True:
            data = (self.c.table("pool_players").select("fotmob_id").eq("season", season)
                    .gte("fetched_at", since_iso).order("fotmob_id").range(start, start + PAGE - 1).execute().data)
            out |= {r["fotmob_id"] for r in data}
            if len(data) < PAGE:
                return out
            start += PAGE

    def latest_season(self):
        data = self.c.table("pool_players").select("season").order("season", desc=True).limit(1).execute().data
        return data[0]["season"] if data else None

    def start_run(self, season) -> int:
        return self.c.table("pool_runs").insert({"season": season}).execute().data[0]["id"]

    def finish_run(self, run_id, status, requests, players, notes=""):
        self.c.table("pool_runs").update({
            "status": status, "requests": requests, "players": players, "notes": notes,
            "finished_at": datetime.now(timezone.utc).isoformat()}).eq("id", run_id).execute()


# --------------------------------------------------------------------------- SQLite
class SqlitePoolRepo:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS pool_players (
                season TEXT, fotmob_id INTEGER, data TEXT NOT NULL, position_group TEXT,
                minutes INTEGER, league_id INTEGER, fetched_at TEXT, PRIMARY KEY (season, fotmob_id));
            CREATE TABLE IF NOT EXISTS pool_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, season TEXT, started_at TEXT, finished_at TEXT,
                status TEXT, requests INTEGER, players INTEGER, notes TEXT);
        """)

    def upsert(self, rows):
        self.db.executemany(
            "INSERT OR REPLACE INTO pool_players VALUES (?,?,?,?,?,?,?)",
            [(r.season, r.fotmob_id, json.dumps(asdict(r)), r.position_group, r.minutes, r.league_id, r.fetched_at)
             for r in rows])
        self.db.commit()

    def load(self, season, group=None, min_minutes=0, league_ids=None):
        sql, args = "SELECT data FROM pool_players WHERE season=? AND minutes>=?", [season, min_minutes]
        if group:
            sql += " AND position_group=?"
            args.append(group)
        if league_ids:
            sql += f" AND league_id IN ({','.join('?' * len(league_ids))})"
            args += list(league_ids)
        return [PoolRow(**json.loads(d)) for (d,) in self.db.execute(sql, args)]

    def fetched_since(self, season, since_iso):
        return {i for (i,) in self.db.execute(
            "SELECT fotmob_id FROM pool_players WHERE season=? AND fetched_at>=?", (season, since_iso))}

    def latest_season(self):
        row = self.db.execute("SELECT MAX(season) FROM pool_players").fetchone()
        return row[0] if row else None

    def start_run(self, season):
        cur = self.db.execute("INSERT INTO pool_runs (season, started_at, status) VALUES (?,?, 'running')",
                              (season, datetime.now(timezone.utc).isoformat()))
        self.db.commit()
        return cur.lastrowid

    def finish_run(self, run_id, status, requests, players, notes=""):
        self.db.execute("UPDATE pool_runs SET status=?, requests=?, players=?, notes=?, finished_at=? WHERE id=?",
                        (status, requests, players, notes, datetime.now(timezone.utc).isoformat(), run_id))
        self.db.commit()


# --------------------------------------------------------------------------- factories
def get_pool_repo() -> PoolRepo:
    client = supabase_client()
    return SupabasePoolRepo(client) if client else SqlitePoolRepo(get_settings().cache_dir / "pool.sqlite")


def get_id_store():
    from scout.store import SqliteIdStore, SupabaseIdStore  # noqa: PLC0415

    client = supabase_client()
    return SupabaseIdStore(client) if client else SqliteIdStore(get_settings().cache_dir / "ids.sqlite")
