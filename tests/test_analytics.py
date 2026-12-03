import pytest

from scout.analytics import per90 as P
from scout.analytics.classify import classify
from scout.analytics.percentiles import MIN_SAMPLE, PoolDefinition, compute, percentile_rank
from scout.metrics import ALL_POOL_KEYS, CATALOG, DERIVED, POSITION_METRICS, Kind
from scout.positions import Group
from scout.sources import fotmob


# ---------------------------------------------------------------- metric config sanity
def test_position_sets_use_known_metrics():
    for group, keys in POSITION_METRICS.items():
        assert 8 <= len(keys) <= 12, group
        assert len(set(keys)) == len(keys), f"duplicate metric in {group}"
        for k in keys:
            assert k in CATALOG, f"{group}: unknown metric {k}"


def test_derived_metrics_reference_counts():
    for key, (num, den) in DERIVED.items():
        assert CATALOG[key].kind is Kind.DERIVED
        assert num in ALL_POOL_KEYS and den in ALL_POOL_KEYS


# ---------------------------------------------------------------- per 90
def test_per90_basic():
    assert P.per90(10, 900) == pytest.approx(1.0)
    assert P.per90(3, 450) == pytest.approx(0.6)


@pytest.mark.parametrize("total,mins", [(None, 900), (5, 0), (5, None), (5, -10)])
def test_per90_invalid(total, mins):
    assert P.per90(total, mins) is None


def test_metric_row_counts_rates_and_missing(load):
    prof = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    row = P.metric_row(prof)
    assert row["non_penalty_xg"] == pytest.approx(7.48 / 1237 * 90)
    assert row["successful_passes_accuracy"] == pytest.approx(78.5)      # rate stays as-is
    assert row["npxg_per_shot"] == pytest.approx(7.48 / 81)               # derived from totals
    assert row["aerials_won"] is None                                    # not on a winger's page -> None, not 0
    assert row["save_percentage"] is None


def test_resolve_minutes_from_per90_when_summary_missing(load):
    prof = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    prof.minutes = None
    assert P.resolve_minutes(prof) == pytest.approx(1237, abs=3)


# ---------------------------------------------------------------- percentiles
def test_percentile_rank_midrank():
    dist = [1, 2, 3, 4]
    assert percentile_rank(0, dist) == 0
    assert percentile_rank(5, dist) == 100
    assert percentile_rank(2.5, dist) == 50
    assert percentile_rank(2, dist) == pytest.approx(37.5)     # 1 below + half of 1 tie
    assert percentile_rank(0, [0] * 10) == 50                   # all tied -> middle


def test_percentile_rank_empty():
    with pytest.raises(ValueError):
        percentile_rank(1, [])


def _pool(key, values):
    return [{key: v} for v in values]


def test_compute_flips_lower_is_better():
    pool = _pool("dispossessed", [i / 10 for i in range(40)])   # 0.0 .. 3.9
    [r] = compute({"dispossessed": 0.05}, ["dispossessed"], pool)
    assert r.percentile > 95                                      # rarely loses the ball = good


def test_compute_small_sample_gives_no_percentile():
    pool = _pool("shots", list(range(MIN_SAMPLE - 1)))
    [r] = compute({"shots": 3.0}, ["shots"], pool)
    assert r.percentile is None and r.sample == MIN_SAMPLE - 1


def test_compute_ignores_missing_pool_values_and_reports_median():
    pool = _pool("shots", list(range(1, 22))) + _pool("shots", [None] * 5)
    [r] = compute({"shots": 11}, ["shots"], pool)
    assert r.sample == 21 and r.pool_median == 11 and r.percentile == pytest.approx(50.0)


def test_compute_missing_player_value():
    [r] = compute({"shots": None}, ["shots"], _pool("shots", range(30)))
    assert r.percentile is None and r.value is None


def test_pool_definition_label():
    d = PoolDefinition(Group.W, "top-5-league", 900, "2026/2027", 143)
    assert d.label() == "vs. top-5-league wingers, 900+ mins, 2026/27 (n=143)"


# ---------------------------------------------------------------- classification
def test_classify_thresholds_and_order():
    pool = [{"shots": v, "goals": v, "fouls": v, "touches": v} for v in range(100)]
    row = {"shots": 95, "goals": 85, "fouls": 90, "touches": 50}
    res = classify(compute(row, ["shots", "goals", "fouls", "touches"], pool))
    assert [p.key for p in res["strengths"]] == ["shots", "goals"]          # sorted best first
    assert [p.key for p in res["weaknesses"]] == ["fouls"]                  # many fouls = weakness
    assert [p.key for p in res["neutral"]] == ["touches"]
    s = res["strengths"][0]
    assert s.unit == "/90" and "96th percentile" in s.describe()   # 95 beats 95 of 0..99 + half a tie = 95.5


def test_classify_boundaries_inclusive():
    pool = [{"shots": v} for v in range(100)]
    # value 79.5 -> exactly 80th percentile with mid-rank on 0..99
    res = classify(compute({"shots": 79.5}, ["shots"], pool))
    assert len(res["strengths"]) == 1
    res = classify(compute({"shots": 29.5}, ["shots"], pool))
    assert len(res["weaknesses"]) == 1


@pytest.mark.parametrize("n,s", [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (12, "12th"),
                                 (13, "13th"), (21, "21st"), (22, "22nd"), (81, "81st"), (92, "92nd"), (100, "100th")])
def test_ordinal(n, s):
    from scout.analytics.classify import ordinal
    assert ordinal(n) == s


def test_team_dependent_metrics_never_classified():
    pool = [{"saves": v} for v in range(100)]
    res = classify(compute({"saves": 1}, ["saves"], pool))
    assert not res["strengths"] and not res["weaknesses"] and len(res["neutral"]) == 1
