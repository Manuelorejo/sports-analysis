"""Transfermarkt: player search and injury history (plain HTML, no JS needed)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from bs4 import BeautifulSoup

from scout.config import get_settings
from scout.sources.http import SourceError, fetch

SOURCE = "transfermarkt"
BASE = "https://www.transfermarkt.com"
_PLAYER_HREF = re.compile(r"/([^/]+)/profil/spieler/(\d+)")
_MAX_PAGES = 10


@dataclass
class TMSearchHit:
    id: int
    slug: str
    name: str
    club: str | None
    position: str | None   # TM short code, e.g. "RW", "CB"
    age: int | None
    nationality: str | None


@dataclass
class Injury:
    season: str               # e.g. "25/26"
    injury: str
    start: date | None
    end: date | None          # None = still injured
    days: int | None
    games_missed: int | None


def search(name: str) -> list[TMSearchHit]:
    cfg = get_settings()
    r = fetch(f"{BASE}/schnellsuche/ergebnis/schnellsuche", source=SOURCE, ttl=cfg.ttl_search,
              params={"query": name})
    return parse_search(r.text)


def injuries(player_id: int, slug: str = "player") -> list[Injury]:
    """Full injury history across all pages."""
    cfg = get_settings()
    out: list[Injury] = []
    for page in range(1, _MAX_PAGES + 1):
        url = f"{BASE}/{slug}/verletzungen/spieler/{player_id}"
        if page > 1:
            url += f"/page/{page}"
        r = fetch(url, source=SOURCE, ttl=cfg.ttl_injuries)
        rows, has_next = parse_injuries(r.text)
        out.extend(rows)
        if not has_next:
            break
    return out


# --------------------------------------------------------------------------- parsers
def parse_search(html: str) -> list[TMSearchHit]:
    soup = BeautifulSoup(html, "lxml")
    box = next((b for b in soup.select("div.box")
                if (h := b.select_one("h2")) and "players" in h.get_text().lower()), None)
    if box is None:
        return []
    hits = []
    for tr in box.select("table.items > tbody > tr"):
        link = tr.select_one("td.hauptlink a[href*='/profil/spieler/']")
        if not link:
            continue
        m = _PLAYER_HREF.search(link["href"])
        if not m:
            continue
        cells = tr.find_all("td", recursive=False)
        centred = [c for c in cells if "zentriert" in (c.get("class") or [])]
        club_link = tr.select_one("table.inline-table a[href*='/verein/']")
        flag = tr.select_one("img.flaggenrahmen")
        hits.append(TMSearchHit(
            id=int(m.group(2)),
            slug=m.group(1),
            name=link.get("title") or link.get_text(strip=True),
            club=club_link.get("title") if club_link else None,
            position=centred[0].get_text(strip=True) if len(centred) > 0 else None,
            age=_int(centred[2].get_text(strip=True)) if len(centred) > 2 else None,
            nationality=flag.get("title") if flag else None,
        ))
    return hits


def parse_injuries(html: str) -> tuple[list[Injury], bool]:
    """Return (injuries on this page, whether a next page exists)."""
    soup = BeautifulSoup(html, "lxml")
    table = soup.select_one("table.items")
    if table is None:
        # A player with no recorded injuries has a page without the table.
        if soup.select_one("div.box") is None:
            raise SourceError(SOURCE, "injury page has unexpected layout")
        return [], False
    rows = []
    for tr in table.select("tbody > tr"):
        tds = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(tds) < 6:
            continue
        rows.append(Injury(
            season=tds[0],
            injury=tds[1],
            start=_tm_date(tds[2]),
            end=_tm_date(tds[3]),
            days=_int(re.sub(r"\D", "", tds[4])),
            games_missed=_int(re.sub(r"\D", "", tds[5])),
        ))
    has_next = soup.select_one("li.tm-pagination__list-item--icon-next-page a") is not None
    return rows, has_next


def _tm_date(s: str) -> date | None:
    for fmt in ("%d/%m/%Y", "%b %d, %Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None
