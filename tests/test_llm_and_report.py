import copy
from datetime import date

import pytest

from scout import report as R
from scout.analytics import injuries as I
from scout.db import PoolRow, SqlitePoolRepo
from scout.llm import guard
from scout.llm import client as llm
from scout.resolver import Resolution
from scout.sources import fotmob, transfermarkt
from scout.sources.http import SourceError
from scout.store import PlayerIds


# ---------------------------------------------------------------- guard
def test_guard_accepts_given_numbers_and_roundings():
    allowed = guard.allowed_numbers({"value": 0.5444, "pct": 99, "mins": 1237, "date": "2031-06-30"})
    assert guard.unverified_numbers("0.54 per 90, 99th percentile, 1237 minutes, until 2031", allowed) == []
    assert guard.unverified_numbers("a 4-3-3 with 2 strikers", allowed) == []          # small ints are fine
    assert guard.unverified_numbers("he scored 23 goals", allowed) == ["23"]


def test_guard_banned_phrases():
    found = guard.banned_phrases({"a": "in the bottom quartile", "b": ["top 25% of wingers", "top 10% is fine"]})
    assert "bottom quartile" in [f.lower() for f in found] and "top 25%" in found
    assert not any("10%" in f for f in found)


# ---------------------------------------------------------------- bands
@pytest.mark.parametrize("p,word", [(99, "elite"), (90, "elite"), (89.6, "elite"), (80, "very good"),
                                    (60, "above average"), (50, "average"), (29, "below average"),
                                    (16, "poor"), (10, "very poor"), (0, "very poor"), (None, None)])
def test_band(p, word):
    assert R.band(p) == word


# ---------------------------------------------------------------- injuries
def inj(season, name, start, end, days, games=1):
    return transfermarkt.Injury(season, name, start, end, days, games)


def test_area_of_specific_before_generic():
    assert I.area_of("Groin strain") == "groin/adductor"
    assert I.area_of("Hamstring injury") == "hamstring"
    assert I.area_of("Muscle tear") == "thigh/muscle"
    assert I.area_of("Cruciate ligament tear") == "knee"
    assert I.area_of("Knock") == "other"


def test_season_codes():
    assert I.season_code(date(2026, 12, 3)) == "26/27"
    assert I.season_code(date(2026, 6, 30)) == "25/26"
    assert I.recent_season_codes(date(2026, 12, 3)) == ["26/27", "25/26", "24/25"]


def test_summary_low_risk_and_totals():
    s = I.summarize([inj("25/26", "Knock", date(2025, 10, 1), date(2025, 10, 5), 5),
                     inj("18/19", "Knee injury", date(2018, 10, 1), date(2018, 12, 1), 60, 8)],
                    today=date(2026, 12, 3))
    assert (s.available, s.count, s.total_days, s.total_games, s.recent_days) == (True, 2, 65, 9, 5)
    assert s.risk == "low" and s.current is None


def test_summary_recurring_soft_tissue_bumps_risk():
    hs = [inj("25/26", "Hamstring injury", date(2025, 9, d), date(2025, 9, d + 5), 6) for d in (1, 10, 20)]
    s = I.summarize(hs, today=date(2026, 12, 3))
    assert s.recurring == ["hamstring"]
    assert s.recent_days == 18 and s.risk == "moderate"          # low by days, bumped for recurrence


def test_summary_high_risk_and_current_injury():
    s = I.summarize([inj("26/27", "Knee surgery", date(2026, 10, 16), None, 130)], today=date(2026, 12, 3))
    assert s.risk == "high" and s.current == "Knee surgery"


def test_summary_unavailable():
    s = I.summarize(None, current_from_profile="Muscle injury")
    assert not s.available and s.current == "Muscle injury" and s.risk is None


# ---------------------------------------------------------------- request parsing
def test_parse_request_heuristic_without_llm():
    p = R.parse_request("Full scouting report on Lamine Yamal, focus on his defending")
    assert p.player == "Lamine Yamal" and p.parsed_by == "heuristic"
    assert R.parse_request("Rodri from Barcelona").player == "Rodri"
    assert R.parse_request("   ").player is None


def test_parse_request_with_llm(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: {
        "player": "Rodri", "club": "Barcelona", "focus": ["defending", "vibes"], "focus_note": "null"})
    p = R.parse_request("rodri from barca, focus on his defending")
    assert (p.player, p.club, p.focus, p.focus_note) == ("Rodri", "Barcelona", ["defending"], None)


# ---------------------------------------------------------------- full report (offline)
@pytest.fixture
def yamal_res(load):
    prof = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    ids = PlayerIds(prof.id, prof.name, prof.club, "2007-07-13", "W", tm_id=937958, tm_slug="lamine-yamal")
    return Resolution("resolved", ids=ids, profile=prof)


@pytest.fixture
def winger_pool(yamal_res):
    from scout.analytics.per90 import metric_row
    base = metric_row(yamal_res.profile)
    repo = SqlitePoolRepo()
    rows = []
    for i in range(40):
        f = 0.3 + i * 0.02
        rows.append(PoolRow("2026/2027", 5000 + i, f"W{i}", "Club", 87, "LaLiga", 83, "W", None, 24, 1500,
                            {k: (v * f if v is not None else None) for k, v in base.items()}))
    repo.upsert(rows)
    return repo


@pytest.fixture
def tm_injuries(monkeypatch, load):
    rows, _ = transfermarkt.parse_injuries(load("tm_injuries_lamine_yamal.html"))
    monkeypatch.setattr(transfermarkt, "injuries", lambda pid, slug="player": rows)
    return rows


def test_build_report_without_llm(yamal_res, winger_pool, tm_injuries):
    rep = R.build_report(yamal_res, R.ParsedRequest("Lamine Yamal", focus=["defending"]), repo=winger_pool)
    assert rep.pool.label().startswith("vs. top-5-league wingers, 900+ mins, 2026/27")
    assert rep.pizza and rep.metrics and rep.strengths
    assert not any(r.metric.category.value == "Goalkeeping" for r in rep.metrics)
    assert rep.injury_summary.available and rep.injury_summary.count == len(tm_injuries)
    assert "analysis" in rep.errors and rep.analysis is None
    assert "percentiles" not in rep.errors and "injuries" not in rep.errors


def test_build_report_sections_degrade(yamal_res, monkeypatch):
    def boom(*a, **k):
        raise SourceError("transfermarkt", "HTTP 503")
    monkeypatch.setattr(transfermarkt, "injuries", boom)
    rep = R.build_report(yamal_res, repo=SqlitePoolRepo())        # empty pool
    assert "hasn't been built" in rep.errors["percentiles"]
    assert "Transfermarkt unavailable" in rep.errors["injuries"]
    assert rep.injury_summary.current == "Muscle injury"          # FotMob's current injury still shown


def test_build_report_with_llm_filters_and_flags(yamal_res, winger_pool, tm_injuries, monkeypatch, load):
    draft = load("llm_analysis_yamal.json")
    calls = []

    def fake_chat(system, user, **k):
        calls.append(user)
        return copy.deepcopy(draft)          # same flawed draft both times

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_json", fake_chat)
    rep = R.build_report(yamal_res, repo=winger_pool)

    assert len(calls) == 2 and "previous draft had problems" in calls[1]     # one corrective retry
    assert "23" in calls[1] and "bottom quartile" in calls[1]
    assert set(rep.analysis["strengths"]) <= {s.key for s in rep.strengths}  # invented key dropped
    assert "made_up_metric" not in rep.analysis["strengths"]
    assert "‑" not in rep.analysis["strengths"].get("non_penalty_xg", "")  # typography normalised
    assert "23" in rep.unverified_numbers and any("quartile" in u for u in rep.unverified_numbers)


def test_payload_has_bands_and_no_raw_floats(yamal_res, winger_pool, tm_injuries):
    rep = R.build_report(yamal_res, repo=winger_pool, with_llm=False)
    payload = R.build_payload(rep)
    assert payload["comparison_pool"] == rep.pool.label()
    assert all("band" in m for m in payload["all_metrics"])
    for m in payload["all_metrics"]:
        assert m["value"] is None or round(m["value"], 2) == m["value"]


# ---------------------------------------------------------------- export
def test_export_html_and_pdf(yamal_res, winger_pool, tm_injuries, monkeypatch):
    from scout import export
    monkeypatch.setattr(export, "_photo", lambda rep: None)
    rep = R.build_report(yamal_res, repo=winger_pool, with_llm=False)
    html = export.to_html(rep)
    assert "Lamine Yamal" in html and html.count("data:image/png;base64") == 2
    assert "Ankle problems" in html and rep.pool.label() in html
    pdf = export.to_pdf(rep)
    assert pdf[:4] == b"%PDF" and len(pdf) > 20_000


def test_format_eur():
    assert R.format_eur(209_364_553) == "€209.4m"
    assert R.format_eur(850_000) == "€850k"
    assert R.format_eur(None) == "n/a"
