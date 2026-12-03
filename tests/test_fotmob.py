import json
from datetime import date

import pytest

from scout.positions import Group
from scout.sources import fotmob
from scout.sources.http import SourceError


def test_parse_search_keeps_only_players(load):
    hits = fotmob.parse_search(load("fotmob_search_rodri.json"))
    assert hits[0].name == "Rodri" and hits[0].id == 675088
    assert all(isinstance(h.id, int) for h in hits)
    # referees in the raw payload are dropped, and duplicates across groups collapse
    assert len({h.id for h in hits}) == len(hits)
    assert not any("Rodrigues" in h.name for h in hits)


def test_parse_player_profile(load):
    p = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    assert p.name == "Lamine Yamal" and p.id == 1467236
    assert p.birth_date == date(2007, 7, 13)
    assert p.age == 19
    assert p.club == "Barcelona" and p.nationality == "Spain"
    assert (p.position_code, p.position_short, p.position_group) == (83, "RW", Group.W)
    assert "AM" in p.other_positions
    assert p.preferred_foot == "Left" and p.height_cm == 178
    assert p.market_value_eur > 100_000_000
    assert p.contract_end == date(2031, 6, 30)
    assert p.photo_url.endswith("/1467236.png")


def test_parse_player_season_stats(load):
    p = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    assert p.stats_competition == "LaLiga" and p.stats_season == "2026/2027"
    assert p.minutes == 1237
    xg = p.stat("expected_goals")
    assert xg.value == pytest.approx(9.85)
    assert xg.per90 == pytest.approx(9.85 / 1237 * 90, rel=0.02)
    assert p.stat("expected_assists").value == pytest.approx(6.02)


def test_parse_goalkeeper(load):
    p = fotmob.parse_player(load("fotmob_player_david_raya.json"))
    assert p.position_group is Group.GK
    groups = {s.group for s in p.stats}
    assert "Goalkeeping" in groups
    assert p.stat("save_percentage") is not None or any(s.title == "Save percentage" for s in p.stats)


def test_extract_next_data_roundtrip():
    payload = {"props": {"pageProps": {"data": {"id": 1, "name": "X"}}}}
    html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script></html>'
    assert fotmob.extract_next_data(html)["name"] == "X"


@pytest.mark.parametrize("html", ["<html></html>",
                                  '<script id="__NEXT_DATA__">{"props":{"pageProps":{"data":null}}}</script>'])
def test_extract_next_data_errors(html):
    with pytest.raises(SourceError):
        fotmob.extract_next_data(html)


def test_parse_stat_list(load):
    rows = fotmob.parse_stat_list(load("fotmob_list_mins_played.json"))
    assert len(rows) == 25
    r = rows[0]
    assert {"player_id", "minutes", "positions", "team"} <= r.keys()
    assert isinstance(r["player_id"], int) and r["minutes"] > 0
    assert all(isinstance(p, int) for p in r["positions"])


def test_age_helper():
    assert fotmob._age(date(2007, 7, 13), today=date(2026, 7, 12)) == 18
    assert fotmob._age(date(2007, 7, 13), today=date(2026, 7, 13)) == 19
