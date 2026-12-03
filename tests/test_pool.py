import copy

import pytest

from scout import pool as pool_mod
from scout.charts.bars import category_bars
from scout.charts.pizza import pizza_chart
from scout.charts.style import to_png
from scout.analytics.percentiles import compute
from scout.db import PoolRow, SqlitePoolRepo
from scout.metrics import POSITION_METRICS
from scout.positions import Group
from scout.sources import fotmob
from scout.sources.http import SourceError


def _row(pid, group="W", mins=1000, league=47, season="2026/2027", **metrics):
    return PoolRow(season, pid, f"P{pid}", "Club", league, "Premier League", 83, group, None, 22, mins, metrics)


def test_sqlite_repo_roundtrip_and_filters():
    repo = SqlitePoolRepo()
    repo.upsert([_row(1, shots=1.0), _row(2, group="ST", shots=2.0), _row(3, mins=500), _row(4, league=99)])
    assert {r.fotmob_id for r in repo.load("2026/2027", "W", 900, [47])} == {1}
    assert repo.load("2026/2027", "W", 900, [47])[0].metrics == {"shots": 1.0}
    assert repo.latest_season() == "2026/2027"
    repo.upsert([_row(1, shots=5.0)])                      # upsert replaces
    assert repo.load("2026/2027", "W", 900, [47])[0].metrics["shots"] == 5.0
    assert repo.fetched_since("2026/2027", "2000-01-01") == {1, 2, 3, 4}


def test_to_pool_row(load):
    prof = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    row = pool_mod.to_pool_row(prof, 87, {"minutes": 1200})
    assert row.position_group == "W" and row.league_name == "LaLiga" and row.season == "2026/2027"
    assert row.minutes == 1237                               # page minutes win over the list's
    assert row.metrics["non_penalty_xg"] == pytest.approx(7.48 / 1237 * 90, abs=1e-4)


def test_to_pool_row_rejects_other_competition(load):
    prof = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    assert pool_mod.to_pool_row(prof, 47, {"minutes": 1200}) is None


def test_build_with_fakes(load, monkeypatch):
    yamal = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    profiles = {}
    for i in range(1, 6):
        p = copy.deepcopy(yamal)
        p.id, p.name = 1000 + i, f"Player {i}"
        profiles[p.id] = p
    minutes = [{"player_id": pid, "name": p.name, "minutes": 1000} for pid, p in profiles.items()]
    minutes.append({"player_id": 9, "name": "Bench", "minutes": 100})          # under threshold

    monkeypatch.setattr(pool_mod, "league_minutes", lambda lg: minutes)

    def fake_get(pid):
        if pid == 1003:
            raise SourceError("fotmob", "HTTP 500")
        return profiles[pid]

    monkeypatch.setattr(fotmob, "get_player_fresh", fake_get)
    repo = SqlitePoolRepo()
    rep = pool_mod.build(repo, [87], min_minutes=900, max_requests=100, batch_size=2)
    assert rep.candidates == 5 and rep.saved == 4 and len(rep.errors) == 1
    assert rep.status == "partial"                                              # had an error
    assert len(repo.load("2026/2027")) == 4

    # second run skips the fresh ones and only retries the failure
    monkeypatch.setattr(fotmob, "get_player_fresh", lambda pid: profiles[pid])
    rep2 = pool_mod.build(repo, [87], min_minutes=900, max_requests=100)
    assert rep2.skipped_fresh == 4 and rep2.saved == 1 and rep2.status == "complete"


def test_build_respects_request_cap(load, monkeypatch):
    yamal = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    monkeypatch.setattr(pool_mod, "league_minutes",
                        lambda lg: [{"player_id": i, "name": str(i), "minutes": 1000} for i in range(50)])
    monkeypatch.setattr(fotmob, "get_player_fresh", lambda pid: yamal)
    rep = pool_mod.build(SqlitePoolRepo(), [87], min_minutes=900, max_requests=12)
    assert rep.status == "partial" and rep.requests == 12


def test_load_pool_widens_small_groups():
    repo = SqlitePoolRepo()
    repo.upsert([_row(i, group="AM") for i in range(10)] + [_row(100 + i, group="W") for i in range(40)]
                + [_row(200 + i, group="CB") for i in range(35)])
    am = pool_mod.load_pool(repo, Group.AM)
    assert len(am.rows) == 50 and am.groups == [Group.AM, Group.W]
    assert am.label == "attacking midfielders & wingers"
    cb = pool_mod.load_pool(repo, Group.CB)
    assert len(cb.rows) == 35 and cb.label is None
    w = pool_mod.load_pool(repo, Group.W)                 # 40 wingers: big enough on its own
    assert w.groups == [Group.W]


def test_leagues_label():
    assert pool_mod.leagues_label([47, 87, 54, 55, 53]) == "top-5-league"
    assert pool_mod.leagues_label([87]) == "LaLiga"


def test_charts_render(load):
    prof = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    from scout.analytics.per90 import metric_row
    row = metric_row(prof)
    pool = [{k: (v * f if v is not None else None) for k, v in row.items()} for f in
            [0.3 + i * 0.03 for i in range(40)]]
    results = compute(row, POSITION_METRICS[Group.W], pool)
    png = to_png(pizza_chart(results, "Lamine Yamal", "RW · Barcelona · 19", "vs. test pool"))
    assert png[:4] == b"\x89PNG" and len(png) > 10_000
    png = to_png(category_bars(compute(row, list(row), pool), "Lamine Yamal", "vs. test pool"))
    assert png[:4] == b"\x89PNG"
