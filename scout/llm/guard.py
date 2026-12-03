"""Check LLM prose for numbers that weren't in the data it was given."""
from __future__ import annotations

import re
from typing import Any, Iterable

_NUM = re.compile(r"(?<![\w.])-?\d+(?:[.,]\d+)?")
# Formations ("4-3-3"), "top 5 leagues", "one of 2", shirt-style small counts: harmless.
SMALL_INT_OK = 11
ALWAYS_OK = {90.0, 100.0}   # "per 90", "out of 100"


def _numbers_in(obj: Any) -> Iterable[float]:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        yield float(obj)
    elif isinstance(obj, str):
        for m in _NUM.finditer(obj):
            try:
                yield float(m.group().replace(",", ""))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _numbers_in(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _numbers_in(v)


def allowed_numbers(payload: Any) -> set[float]:
    out: set[float] = set()
    for x in _numbers_in(payload):
        for d in (0, 1, 2):
            out.add(round(x, d))
        out.add(round(x * 100, 0))   # 0.94 written as 94%
    return out


def unverified_numbers(text: str, allowed: set[float]) -> list[str]:
    bad = []
    for m in _NUM.finditer(text or ""):
        raw = m.group()
        try:
            val = float(raw.replace(",", ""))
        except ValueError:
            continue
        if (val.is_integer() and 0 <= val <= SMALL_INT_OK) or val in ALWAYS_OK:
            continue
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        if round(val, decimals) in allowed or val in allowed:
            continue
        bad.append(raw)
    return bad


def check_analysis(analysis: dict, payload: dict) -> list[str]:
    allowed = allowed_numbers(payload)
    found: list[str] = []
    for v in _strings(analysis):
        found += unverified_numbers(v, allowed)
    return sorted(set(found))


# Ranking words the model must not invent: bands come from Python (see report.band).
_BANNED = re.compile(
    r"\b(?:(?:top|bottom|upper|lower|first|last)\s+)?(?:deciles?|quartiles?|quintiles?)\b"   # "bottom quartile"
    r"|\b(?:top|bottom)\s+(?!10%)\d+\s*%"                                                   # "top 25%" (10% = band)
    r"|\b(?:top|bottom)\s+(?:half|third)\b",
    re.I)


def banned_phrases(analysis: dict) -> list[str]:
    found = []
    for v in _strings(analysis):
        found += [m.group(0) for m in _BANNED.finditer(v)]
    return sorted(set(found), key=str.lower)


def _strings(obj: Any) -> Iterable[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)
