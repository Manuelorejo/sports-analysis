from scout import resolver as R
from scout.sources import fotmob, goal_api, transfermarkt
from scout.store import SqliteIdStore


def hits(load, name):
    return fotmob.parse_search(load(f"fotmob_search_{name}.json"))


def test_normalization():
    assert R.norm_name("Vinícius Júnior") == "vinicius junior"
    assert R.norm_club("FC Barcelona") == "barcelona"
    assert R.club_score("Arsenal FC", "Arsenal") == 100


def test_unique_name_resolves(load):
    ranked = R.rank_fotmob_hits("Rodri", hits(load, "rodri"))
    assert ranked[0].fotmob_id == 675088
    assert not R.is_ambiguous(ranked)


def test_same_name_resolved_by_popularity(load):
    ranked = R.rank_fotmob_hits("Reece James", hits(load, "reece_james"))
    assert ranked[0].club == "Chelsea"
    assert not R.is_ambiguous(ranked)


def test_surname_only_is_ambiguous(load):
    ranked = R.rank_fotmob_hits("Martinez", hits(load, "martinez"))
    assert R.is_ambiguous(ranked)
    assert {c.name for c in ranked[:3]} >= {"Lisandro Martínez", "Emiliano Martínez", "Lautaro Martínez"}


def test_club_hint_breaks_tie(load):
    ranked = R.rank_fotmob_hits("Martinez", hits(load, "martinez"), club_hint="Inter Milan")
    assert ranked[0].name == "Lautaro Martínez"
    assert not R.is_ambiguous(ranked)


def test_tm_match_prefers_right_player(load):
    profile = fotmob.parse_player(load("fotmob_player_rodri.json"))
    tm_hits = transfermarkt.parse_search(load("tm_search_rodri.html"))
    best = R.best_tm_match(profile, tm_hits)
    assert best.id == 357565   # Rodri, not Rodrygo


def test_tm_match_rejects_wrong_age(load):
    profile = fotmob.parse_player(load("fotmob_player_rodri.json"))
    impostor = transfermarkt.TMSearchHit(1, "rodri", "Rodri", "FC Barcelona", "DM", age=19, nationality="Spain")
    assert R.best_tm_match(profile, [impostor]) is None


def test_goal_match_skips_national_team_record(load):
    profile = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))
    goal_hits = [goal_api.parse_player(p) for p in load("goal_search_lamine_yamal.json")["data"]]
    assert any(h.team == "Spain" for h in goal_hits)
    assert R.best_goal_match(profile, goal_hits) is None


def test_resolver_flow_and_alias_cache(load, monkeypatch):
    calls = {"search": 0}
    yamal = fotmob.parse_player(load("fotmob_player_lamine_yamal.json"))

    def fake_search(q):
        calls["search"] += 1
        return fotmob.parse_search([{"suggestions": [
            {"type": "player", "id": "1467236", "name": "Lamine Yamal", "teamId": 8634,
             "teamName": "Barcelona", "score": 301294}]}])

    monkeypatch.setattr(fotmob, "search", fake_search)
    monkeypatch.setattr(fotmob, "get_player", lambda pid: yamal)
    monkeypatch.setattr(transfermarkt, "search", lambda n: [transfermarkt.TMSearchHit(
        937958, "lamine-yamal", "Lamine Yamal", "FC Barcelona", "RW", 19, "Spain")])
    store = SqliteIdStore()
    res = R.Resolver(store, use_goal_api=False).resolve("lamine yamal")
    assert res.status == "resolved"
    assert (res.ids.fotmob_id, res.ids.tm_id, res.ids.position_group) == (1467236, 937958, "W")

    again = R.Resolver(store, use_goal_api=False).resolve("Lamine  Yamal")
    assert again.status == "resolved" and calls["search"] == 1   # alias hit, no second search


def test_resolver_degrades_when_transfermarkt_down(load, monkeypatch):
    from scout.sources.http import SourceError

    raya = fotmob.parse_player(load("fotmob_player_david_raya.json"))
    monkeypatch.setattr(fotmob, "get_player", lambda pid: raya)

    def boom(name):
        raise SourceError("transfermarkt", "HTTP 503")

    monkeypatch.setattr(transfermarkt, "search", boom)
    res = R.Resolver(SqliteIdStore(), use_goal_api=False).resolve_id(562727)
    assert res.status == "resolved" and res.ids.tm_id is None
    assert any("Transfermarkt unavailable" in w for w in res.warnings)


def test_missing_tm_link_is_retried_next_time(load, monkeypatch):
    """A blocked Transfermarkt search must not leave the player unlinked until the record ages out."""
    from scout.sources.http import SourceError

    raya = fotmob.parse_player(load("fotmob_player_david_raya.json"))
    monkeypatch.setattr(fotmob, "get_player", lambda pid: raya)
    store = SqliteIdStore()

    def blocked(name):
        raise SourceError("transfermarkt", "HTTP 202 challenge page", status=202)

    monkeypatch.setattr(transfermarkt, "search", blocked)
    assert R.Resolver(store, use_goal_api=False).resolve_id(562727).ids.tm_id is None

    monkeypatch.setattr(transfermarkt, "search", lambda n: [transfermarkt.TMSearchHit(
        262749, "david-raya", raya.name, raya.club, "GK", raya.age, raya.nationality)])
    assert R.Resolver(store, use_goal_api=False).resolve_id(562727).ids.tm_id == 262749
