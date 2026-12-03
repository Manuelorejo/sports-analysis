"""Settings loading, the Groq key re-check, and how bot-protection (HTTP 202) is reported."""
import sys
import types

import pytest

from scout import config
from scout.llm import client as llm_client
from scout.sources import http

FETCH = http.fetch            # the real one: conftest swaps http.fetch out during tests
CLIENT = llm_client._client


class FakeResp:
    def __init__(self, status, headers=None, text=""):
        self.status_code, self.headers, self.text = status, headers or {}, text
        self.from_cache, self.url = False, "https://example.test/x"


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), 0

    def get(self, url, **kw):
        if kw.get("only_if_cached"):
            return FakeResp(504)
        self.calls += 1
        return self.responses.pop(0)


@pytest.fixture
def fake_session(monkeypatch):
    def make(*responses):
        sess = FakeSession(responses)
        monkeypatch.setattr(http, "session", lambda: sess)
        monkeypatch.setattr(http, "_backoff", lambda *a: None)
        monkeypatch.setattr(http._throttle, "wait", lambda *a: None)
        return sess
    return make


def test_202_challenge_retried_then_reported(fake_session):
    sess = fake_session(*[FakeResp(202) for _ in range(5)])
    with pytest.raises(http.SourceError) as exc:
        FETCH("https://example.test/x", source="transfermarkt")
    assert sess.calls == http.CHALLENGE_RETRIES + 1
    assert exc.value.status == 202 and "bot protection" in str(exc.value)


def test_202_challenge_that_clears_returns_page(fake_session):
    sess = fake_session(FakeResp(202), FakeResp(200, text="<html>ok</html>"))
    r = FETCH("https://example.test/x", source="transfermarkt")
    assert r.status == 200 and r.text == "<html>ok</html>" and sess.calls == 2


def test_streamlit_secrets_flatten_sections(monkeypatch):
    secrets = {"SUPABASE_URL": "https://x.supabase.co", "groq": {"GROQ_API_KEY": "gsk_test"},
               "email": {"smtp_user": "a@b.test", "nested": {"deep": "ignored"}}}
    monkeypatch.setitem(sys.modules, "streamlit", types.SimpleNamespace(secrets=secrets))
    flat = config._streamlit_secrets()
    assert flat == {"SUPABASE_URL": "https://x.supabase.co", "GROQ_API_KEY": "gsk_test", "SMTP_USER": "a@b.test"}


def test_groq_key_added_later_is_picked_up(monkeypatch):
    keys = iter([None, "gsk_added_later"])
    monkeypatch.setattr(llm_client, "get_settings", _settings_seq(keys))
    monkeypatch.setattr(llm_client, "_make_client", lambda key: ("client", key))
    assert CLIENT() == ("client", "gsk_added_later")


def _settings_seq(keys):
    """A get_settings stand-in whose key changes after cache_clear()."""
    state = {"key": next(keys)}

    def get():
        return types.SimpleNamespace(groq_api_key=state["key"])

    def clear():
        state["key"] = next(keys)
    get.cache_clear = clear
    return get
