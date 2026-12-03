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
    newsletter_name: str = "One to Watch"
    newsletter_max_age: int = 21            # age on the issue date
    # Candidates come from the full league minute lists, not just the 900-minute pool:
    # only ~30 under-21s clear 900 minutes in the top 5 leagues by December.
    newsletter_min_minutes: int = 450
    newsletter_leagues: list[int] | None = None   # None = same as pool_leagues
    newsletter_max_profile_fetches: int = 40      # per run, while looking for an eligible player
    app_base_url: str = "http://localhost:8501"   # public Streamlit URL, used for unsubscribe links

    # --- Email ---
    email_provider: str = "smtp"            # "smtp" (e.g. Gmail + app password) or "resend"
    email_from: str | None = None           # e.g. "One to Watch <you@gmail.com>"
    email_reply_to: str | None = None
    resend_api_key: str | None = None
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465                    # implicit TLS; 587 uses STARTTLS
    smtp_user: str | None = None
    smtp_password: str | None = None        # Gmail: an app password, not your account password


def _streamlit_secrets() -> dict[str, str]:
    """Return st.secrets as a flat dict when running under Streamlit, else {}.

    Top-level keys and keys one section down both count, so GROQ_API_KEY works
    whether it is pasted at the top or under a heading such as [groq] or [secrets].
    """
    try:
        import streamlit as st  # noqa: PLC0415

        flat: dict[str, str] = {}
        for k, v in st.secrets.items():
            if hasattr(v, "items"):
                for k2, v2 in v.items():
                    if not hasattr(v2, "items"):
                        flat.setdefault(k2.upper(), str(v2))
            else:
                flat[k.upper()] = str(v)       # top level wins over sections
        return flat
    except Exception:
        return {}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    for key, value in _streamlit_secrets().items():
        os.environ.setdefault(key, value)
    return Settings()
