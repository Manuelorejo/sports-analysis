"""Refresh the saved sample responses in tests/fixtures (uses the HTTP cache when fresh).

    python -m scripts.save_fixtures

FotMob player payloads are trimmed to the keys the parser reads, and stat lists to
their first rows, so fixtures stay small. Tests never hit the network.
"""
from __future__ import annotations

import json
from pathlib import Path

from scout.sources import fotmob, transfermarkt
from scout.sources.http import fetch

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
PLAYER_KEYS = ["id", "name", "birthDate", "contractEnd", "primaryTeam", "positionDescription",
               "injuryInformation", "playerInformation", "mainLeague", "statSeasons"]
PLAYERS = {"lamine_yamal": 1467236, "david_raya": 562727, "rodri": 675088, "florian_wirtz": 1152455}
SEARCHES = ["Martinez", "Reece James", "Rodri"]


def dump(name: str, data) -> None:
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", name)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for slug, pid in PLAYERS.items():
        d = fotmob.extract_next_data(fetch(f"{fotmob.BASE}/players/{pid}", source="fotmob").text)
        trimmed = {k: d.get(k) for k in PLAYER_KEYS}
        trimmed["firstSeasonStats"] = {"statsSection": (d.get("firstSeasonStats") or {}).get("statsSection")}
        dump(f"fotmob_player_{slug}.json", trimmed)
    for q in SEARCHES:
        r = fetch(f"{fotmob.BASE}/api/data/search/suggest", source="fotmob", params={"term": q, "lang": "en"})
        dump(f"fotmob_search_{q.lower().replace(' ', '_')}.json", r.json())
    for url in fotmob.league_stat_urls(47):
        if url.endswith(("/mins_played.json", "/expected_assists.json")):
            payload = fetch(url, source="fotmob").json()
            for top in payload.get("TopLists", []):
                top["StatList"] = top["StatList"][:25]
            dump("fotmob_list_" + url.rsplit("/", 1)[1], payload)

    for q, fname in [("Reece James", "tm_search_reece_james.html"), ("Rodri", "tm_search_rodri.html")]:
        html = fetch(f"{transfermarkt.BASE}/schnellsuche/ergebnis/schnellsuche", source="transfermarkt",
                     params={"query": q}).text
        (OUT / fname).write_text(html, encoding="utf-8")
        print("wrote", fname)
    for pid, slug, fname in [(472423, "reece-james", "tm_injuries_reece_james_p1.html"),
                             (937958, "lamine-yamal", "tm_injuries_lamine_yamal.html")]:
        html = fetch(f"{transfermarkt.BASE}/{slug}/verletzungen/spieler/{pid}", source="transfermarkt").text
        (OUT / fname).write_text(html, encoding="utf-8")
        print("wrote", fname)


if __name__ == "__main__":
    main()
