import json
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def load():
    def _load(name: str):
        text = (FIX / name).read_text(encoding="utf-8")
        return json.loads(text) if name.endswith(".json") else text
    return _load


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail loudly if any test tries a real HTTP request, Supabase call or Groq call."""
    def _blocked(*a, **k):
        raise AssertionError("tests must not touch the network")
    monkeypatch.setattr("scout.sources.http.fetch", _blocked)
    for mod in ("fotmob", "transfermarkt", "goal_api"):
        monkeypatch.setattr(f"scout.sources.{mod}.fetch", _blocked)
    # .env may hold real credentials: force local/offline backends.
    monkeypatch.setattr("scout.db.supabase_client", lambda: None)
    monkeypatch.setattr("scout.cache.supabase_client", lambda: None)
    monkeypatch.setattr("scout.llm.client._client", lambda: None)
    # Never send real email, whatever .env holds.
    monkeypatch.setattr("scout.newsletter.sender.smtplib.SMTP_SSL", _blocked)
    monkeypatch.setattr("scout.newsletter.sender.smtplib.SMTP", _blocked)
    monkeypatch.setattr("scout.newsletter.sender.requests.Session", _blocked)
    import scout.cache
    scout.cache._memory.clear()
