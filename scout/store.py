"""Cross-source player-id mapping store.

`IdStore` is the interface. `SupabaseIdStore` is used when Supabase is configured
(mappings survive Streamlit Cloud restarts); `SqliteIdStore` is the local
fallback and what tests use. Pick one with `scout.db.get_id_store()`.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Protocol

from unidecode import unidecode


@dataclass
class PlayerIds:
    fotmob_id: int
    name: str
    club: str | None = None
    birth_date: str | None = None        # ISO date
    position_group: str | None = None
    tm_id: int | None = None
    tm_slug: str | None = None
    goal_id: str | None = None
    whoscored_id: int | None = None
    confirmed: bool = False              # True once a user picked it from an ambiguous list
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def age_days(self) -> float:
        try:
            ts = datetime.fromisoformat(self.updated_at)
        except ValueError:
            return 1e9
        return (datetime.now(timezone.utc) - ts).total_seconds() / 86400


def normalize_query(q: str) -> str:
    return " ".join(unidecode(q).lower().split())


class IdStore(Protocol):
    def get(self, fotmob_id: int) -> PlayerIds | None: ...
    def save(self, ids: PlayerIds) -> None: ...
    def alias(self, query: str) -> int | None: ...
    def save_alias(self, query: str, fotmob_id: int) -> None: ...


class SqliteIdStore:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS player_ids (fotmob_id INTEGER PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS player_aliases (query TEXT PRIMARY KEY, fotmob_id INTEGER NOT NULL);
            """
        )

    def get(self, fotmob_id: int) -> PlayerIds | None:
        row = self.db.execute("SELECT data FROM player_ids WHERE fotmob_id=?", (fotmob_id,)).fetchone()
        return PlayerIds(**json.loads(row[0])) if row else None

    def save(self, ids: PlayerIds) -> None:
        self.db.execute("INSERT OR REPLACE INTO player_ids VALUES (?, ?)",
                        (ids.fotmob_id, json.dumps(asdict(ids), default=_json_default)))
        self.db.commit()

    def alias(self, query: str) -> int | None:
        row = self.db.execute("SELECT fotmob_id FROM player_aliases WHERE query=?",
                              (normalize_query(query),)).fetchone()
        return row[0] if row else None

    def save_alias(self, query: str, fotmob_id: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO player_aliases VALUES (?, ?)",
                        (normalize_query(query), fotmob_id))
        self.db.commit()


class SupabaseIdStore:
    """Same interface, backed by the `players` and `player_aliases` tables."""

    def __init__(self, client):
        self.c = client

    def get(self, fotmob_id: int) -> PlayerIds | None:
        data = self.c.table("players").select("*").eq("fotmob_id", fotmob_id).limit(1).execute().data
        return PlayerIds(**data[0]) if data else None

    def save(self, ids: PlayerIds) -> None:
        row = asdict(ids)
        row["birth_date"] = row["birth_date"] or None
        self.c.table("players").upsert(row).execute()

    def alias(self, query: str) -> int | None:
        data = (self.c.table("player_aliases").select("fotmob_id")
                .eq("query", normalize_query(query)).limit(1).execute().data)
        return data[0]["fotmob_id"] if data else None

    def save_alias(self, query: str, fotmob_id: int) -> None:
        self.c.table("player_aliases").upsert({"query": normalize_query(query), "fotmob_id": fotmob_id}).execute()


def _json_default(o):
    if isinstance(o, date):
        return o.isoformat()
    raise TypeError(type(o))
