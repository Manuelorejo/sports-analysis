import pytest

from scout.sources import goal_api


class FakeResp:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body or {}
        self.headers = headers or {}

    def json(self):
        return self._body


@pytest.fixture(autouse=True)
def reset_quota():
    goal_api.quota.limit = goal_api.quota.remaining = goal_api.quota.reset_epoch = None
    yield


def test_quota_exceeded_is_not_retried():
    assert goal_api._should_retry(FakeResp(429, {"code": "QUOTA_EXCEEDED"})) is False
    assert goal_api.quota.remaining == 0


def test_per_minute_429_and_5xx_are_retried():
    assert goal_api._should_retry(FakeResp(429, {"code": "RATE_LIMITED"})) is True
    assert goal_api._should_retry(FakeResp(503)) is True
    assert goal_api._should_retry(FakeResp(404)) is False


def test_quota_headers_recorded():
    goal_api._record_quota(FakeResp(200, headers={
        "x-ratelimit-limit": "1000", "x-ratelimit-remaining": "990", "x-ratelimit-reset": "1796342400"}))
    assert (goal_api.quota.limit, goal_api.quota.remaining) == (1000, 990)


def test_refuses_calls_at_reserve(monkeypatch):
    monkeypatch.setenv("GOAL_API_KEY", "test")
    from scout.config import get_settings
    get_settings.cache_clear()
    goal_api.quota.remaining = 10
    goal_api.quota.reset_epoch = 10**12
    with pytest.raises(goal_api.QuotaExhausted):
        goal_api.search_players("anyone")
    get_settings.cache_clear()


def test_parse_player(load):
    p = goal_api.parse_player(load("goal_search_lamine_yamal.json")["data"][0])
    assert p.position == "Forwards" and p.age == 19 and p.team == "Spain"
