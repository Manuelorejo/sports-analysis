"""Central settings.

Values come from (in order): real environment variables, a local `.env` file,
and — when running on Streamlit Community Cloud — `st.secrets` (merged in by
`load_settings`). Nothing secret has a default here.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    # --- API keys (all optional at import time; each feature checks what it needs) ---
    goal_api_key: str | None = None
    groq_api_key: str | None = None
    supabase_url: str | None = Field(
        default=None, validation_alias=AliasChoices("SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL"))
    # Server-side key: the newer "secret" key (sb_secret_...) or the legacy service_role JWT.
    # Never the publishable/anon key: RLS blocks it from every table.
    supabase_key: str | None = Field(
        default=None, validation_alias=AliasChoices("SUPABASE_KEY", "SUPABASE_SECRET_KEY",
                                                    "SUPABASE_SERVICE_ROLE_KEY"))

    # --- LLM (Groq). Check https://api.groq.com/openai/v1/models: the catalogue changes. ---
    groq_model: str = "openai/gpt-oss-120b"        # analysis / long-form writing
    groq_fast_model: str = "openai/gpt-oss-20b"    # prompt parsing and other small tasks

    # --- HTTP / scraping ---
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )
    min_delay_seconds: float = 2.5          # between requests to the same host
    max_retries: int = 4
    cache_dir: Path = ROOT / ".cache"
    # TTLs in seconds
    ttl_stats: int = 24 * 3600
    ttl_profile: int = 7 * 24 * 3600
    ttl_injuries: int = 14 * 24 * 3600
    ttl_search: int = 7 * 24 * 3600

    # --- GOAL API ---
    goal_api_base: str = "https://api.goal-api.com/v1"
    goal_api_reserve: int = 50   # stop calling when the daily allowance drops to this

    # --- Comparison pool ---
    # FotMob league ids: 47 Premier League, 87 LaLiga, 54 Bundesliga, 55 Serie A, 53 Ligue 1
    pool_leagues: list[int] = Field(default_factory=lambda: [47, 87, 54, 55, 53])
    pool_min_minutes: int = 900

    # --- Newsletter ---
    newsletter_max_age: int = 21


def _streamlit_secrets() -> dict[str, str]:
    """Return st.secrets as a flat dict when running under Streamlit, else {}."""
    try:
        import streamlit as st  # noqa: PLC0415

        return {k.upper(): str(v) for k, v in st.secrets.items() if not isinstance(v, dict)}
    except Exception:
        return {}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    for key, value in _streamlit_secrets().items():
        os.environ.setdefault(key, value)
    return Settings()
