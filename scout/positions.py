"""Map FotMob's detailed positions to the 8 comparison groups.

Why groups at all? A percentile only means something against players who do the
same job: a centre-back's 1.5 tackles per 90 and a striker's 1.5 tackles per 90
tell very different stories. Eight groups is the usual analytics compromise —
fine enough to separate jobs, coarse enough that each group has a decent sample
(roughly 60–150 players per group across the top 5 leagues at 900+ minutes).

FotMob encodes position as a pitch-grid code: `row * 10 + column`.
  row:    1 GK | 3 back line | 5-6 wing-backs / defensive mid | 7 central mid
          8 attacking mid / wingers | 10-11 forwards
  column: 1..9 from right touchline to left, 5 = dead centre
Checked against every player in the 2026/27 Premier League and LaLiga minutes
lists, e.g. 32 RB (Mukiele), 33-37 CBs (van Dijk 36), 38 LB, 62/68 wing-backs
(Bogle, Mitchell), 64/66 DM, 73-77 CM, 72/78 wide mids, 83/87 wingers,
85 AM (Palmer), 103/107 wide forwards (Barcola), 104-106/115 strikers (Haaland 115).
"""
from __future__ import annotations

from enum import Enum


class Group(str, Enum):
    GK = "GK"   # goalkeeper
    CB = "CB"   # centre-back
    FB = "FB"   # full-back / wing-back
    DM = "DM"   # defensive midfielder
    CM = "CM"   # central midfielder
    AM = "AM"   # attacking midfielder (the "No. 10")
    W = "W"     # winger (incl. wide midfielders)
    ST = "ST"   # striker / centre-forward


GROUP_LABELS = {
    Group.GK: "goalkeepers",
    Group.CB: "centre-backs",
    Group.FB: "full-backs",
    Group.DM: "defensive midfielders",
    Group.CM: "central midfielders",
    Group.AM: "attacking midfielders",
    Group.W: "wingers",
    Group.ST: "strikers",
}

# When a group's pool is too small (pure No. 10s are rare: ~10 in the top 5 leagues
# at 900+ minutes by December), widen it with the most similar role. Attacking
# midfielders and wingers do the same job (create and shoot from the final third)
# from different starting spots, so analysts often pool them together.
POOL_FALLBACK: dict[Group, list[Group]] = {
    Group.AM: [Group.W],
    Group.W: [Group.AM],
    Group.CM: [Group.DM],
    Group.DM: [Group.CM],
    Group.ST: [Group.AM, Group.W],
    Group.FB: [],
    Group.CB: [],
    Group.GK: [],
}
MIN_POOL_SIZE = 30


def pool_label(groups: list[Group]) -> str:
    if groups == [Group.AM, Group.W] or groups == [Group.W, Group.AM]:
        return "attacking midfielders & wingers"
    return " & ".join(GROUP_LABELS[g] for g in groups)


_TOUCHLINE = {1, 2, 8, 9}        # hugging the touchline
_NOT_CENTRE = {1, 2, 3, 4, 6, 7, 8, 9}


def group_from_code(code: int | str | None) -> Group | None:
    """FotMob numeric position code -> Group. Returns None for unknown codes."""
    if code is None:
        return None
    try:
        code = int(code)
    except (TypeError, ValueError):
        return None
    row, col = divmod(code, 10)
    if not 1 <= col <= 9:
        return None
    if row == 1:
        return Group.GK
    if row in (2, 3, 4):                      # back line
        return Group.FB if col in _TOUCHLINE else Group.CB
    if row == 5:                              # wing-backs
        return Group.FB
    if row == 6:                              # deep midfield: wide = wing-back
        return Group.FB if col in _TOUCHLINE else Group.DM
    if row == 7:                              # midfield line: wide = wide midfielder
        return Group.W if col in _TOUCHLINE else Group.CM
    if row == 8:                              # behind the striker: only dead centre is a No. 10
        return Group.W if col in _NOT_CENTRE else Group.AM
    if row in (9, 10, 11, 12):                # forward line: wide = inverted/wide forward
        return Group.W if col in {1, 2, 3, 7, 8, 9} else Group.ST
    return None


# FotMob's string keys, used when only a label is available.
_KEY_TO_GROUP = {
    "keeper_long": Group.GK, "keeper": Group.GK, "goalkeeper": Group.GK,
    "centerback": Group.CB,
    "rightback": Group.FB, "leftback": Group.FB,
    "right_wing_back": Group.FB, "left_wing_back": Group.FB,
    "centerdefensivemidfielder": Group.DM,
    "centermidfielder": Group.CM,
    "rightmidfielder": Group.W, "leftmidfielder": Group.W,
    "centerattackingmidfielder": Group.AM,
    "rightwinger": Group.W, "leftwinger": Group.W,
    "striker": Group.ST, "centerforward": Group.ST,
}


def group_from_key(key: str | None) -> Group | None:
    return _KEY_TO_GROUP.get((key or "").lower())
