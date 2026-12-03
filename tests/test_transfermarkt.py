from datetime import date

import pytest

from scout.sources import transfermarkt as tm


def test_parse_search(load):
    hits = tm.parse_search(load("tm_search_reece_james.html"))
    assert hits[0].id == 472423 and hits[0].slug == "reece-james"
    assert hits[0].club == "Chelsea FC" and hits[0].position == "RB" and hits[0].age == 26
    assert hits[0].nationality == "England"
    assert any(h.club == "Sheffield Wednesday" for h in hits)


def test_parse_search_empty():
    assert tm.parse_search("<html><body>nothing</body></html>") == []


def test_parse_injuries_paginated(load):
    rows, has_next = tm.parse_injuries(load("tm_injuries_reece_james_p1.html"))
    assert has_next is True
    assert len(rows) >= 10
    first = rows[0]
    assert first.season.count("/") == 1
    assert isinstance(first.start, date)
    assert first.days and first.days > 0


def test_parse_injuries_single_page(load):
    rows, has_next = tm.parse_injuries(load("tm_injuries_lamine_yamal.html"))
    assert has_next is False
    assert rows[0].injury == "Ankle problems"
    assert rows[0].start == date(2026, 11, 23) and rows[0].days == 6 and rows[0].games_missed == 1


@pytest.mark.parametrize("s,expected", [
    ("23/11/2026", date(2026, 11, 23)),
    ("Nov 23, 2026", date(2026, 11, 23)),
    ("-", None),
    ("", None),
])
def test_tm_date(s, expected):
    assert tm._tm_date(s) == expected
