"""On-demand scouting report: prompt -> parse -> resolve -> data -> percentiles -> LLM analysis.

Every section degrades on its own: a failing source becomes an entry in
`Report.errors` and the rest of the report is still produced.
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone

from scout.analytics.classify import Point, classify
from scout.analytics.injuries import InjurySummary, summarize
from scout.analytics.per90 import metric_row, resolve_minutes
from scout.analytics.percentiles import MetricResult, PoolDefinition, compute
from scout.cache import cached_json
from scout.config import get_settings
from scout.db import PoolRepo, get_pool_repo
from scout.llm import client as llm
from scout.llm import prompts
from scout.llm.guard import banned_phrases, check_analysis
from scout.metrics import CATALOG, Category, POSITION_METRICS
from scout.pool import LEAGUE_NAMES, leagues_label, load_pool
from scout.positions import Group
from scout.resolver import Resolution
from scout.sources import transfermarkt
from scout.sources.fotmob import PlayerProfile
from scout.sources.http import SourceError
from scout.store import PlayerIds

log = logging.getLogger(__name__)
FOCUS_VALUES = {"attacking", "passing", "possession", "defending", "goalkeeping", "injuries", "physical", "tactical"}
MAX_POINTS_TO_LLM = 6


# --------------------------------------------------------------------------- request parsing
@dataclass
class ParsedRequest:
    player: str | None
    club: str | None = None
    focus: list[str] = field(default_factory=list)
    focus_note: str | None = None
    parsed_by: str = "llm"


_FILLER = re.compile(r"\b(full|quick|short|detailed|scouting|scout|report|on|for|about|please|of|the|a|an|me|give|"
                     r"write|make|analysis|analyse|analyze|player|profile)\b", re.I)


def parse_request(prompt: str) -> ParsedRequest:
    prompt = (prompt or "").strip()
    if not prompt:
        return ParsedRequest(None, parsed_by="empty")
    if llm.available():
        try:
            d = llm.chat_json(prompts.PARSE_SYSTEM, prompts.parse_user(prompt), fast=True,
                              max_tokens=300, temperature=0.0)
            focus = [f for f in d.get("focus") or [] if f in FOCUS_VALUES]
            return ParsedRequest(_clean(d.get("player")), _clean(d.get("club")), focus, _clean(d.get("focus_note")))
        except llm.LLMError as exc:
            log.warning("prompt parsing fell back to heuristics: %s", exc)
    # Fallback: drop filler words and anything after a comma / "focus".
    name = re.split(r",|\bfocus\b|\bfrom\b|\bat\b", prompt, maxsplit=1, flags=re.I)[0]
    name = " ".join(_FILLER.sub(" ", name).split())
    return ParsedRequest(name or None, parsed_by="heuristic")


def _clean(v):
    return v.strip() if isinstance(v, str) and v.strip() and v.strip().lower() != "null" else None


# --------------------------------------------------------------------------- report
@dataclass
class Report:
    profile: PlayerProfile
    ids: PlayerIds
    minutes: int | None
    focus: list[str]
    focus_note: str | None
    pool: PoolDefinition | None = None
    pizza: list[MetricResult] = field(default_factory=list)
    metrics: list[MetricResult] = field(default_factory=list)
    strengths: list[Point] = field(default_factory=list)
    weaknesses: list[Point] = field(default_factory=list)
    injuries: list[transfermarkt.Injury] | None = None
    injury_summary: InjurySummary | None = None
    analysis: dict | None = None
    unverified_numbers: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)      # section -> why it's unavailable
    notes: list[str] = field(default_factory=list)            # caveats shown to the reader
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC"))

    @property
    def group(self) -> Group | None:
        return self.profile.position_group


def build_report(res: Resolution, parsed: ParsedRequest | None = None, *, repo: PoolRepo | None = None,
                 with_llm: bool = True) -> Report:
    assert res.status == "resolved" and res.profile and res.ids
    parsed = parsed or ParsedRequest(res.profile.name)
    p = res.profile
    rep = Report(p, res.ids, resolve_minutes(p), parsed.focus, parsed.focus_note, notes=list(res.warnings))

    add_percentiles(rep, repo)
    _injuries(rep)
    if with_llm:
        _analysis(rep)
    return rep


def add_percentiles(rep: Report, repo: PoolRepo | None) -> None:
    """Fill pool, pizza, metrics, strengths/weaknesses and caveat notes on `rep`."""
    cfg = get_settings()
    p = rep.profile
    if p.position_group is None:
        rep.errors["percentiles"] = "FotMob doesn't list a position for this player."
        return
    if not p.stats:
        rep.errors["percentiles"] = f"No {p.stats_season or 'current'} season stats on FotMob yet."
        return
    try:
        loaded = load_pool(repo or get_pool_repo(), p.position_group)
    except Exception as exc:  # storage down: the profile & injuries can still be shown
        rep.errors["percentiles"] = f"Comparison pool unavailable ({type(exc).__name__})."
        return
    if not loaded.rows:
        rep.errors["percentiles"] = "The comparison pool hasn't been built yet (run jobs/build_pool.py)."
        return

    row = metric_row(p, rep.minutes)
    pool = [r.metrics for r in loaded.rows if r.fotmob_id != p.id] + [row]
    rep.pool = PoolDefinition(p.position_group, leagues_label(cfg.pool_leagues), cfg.pool_min_minutes,
                              loaded.season or p.stats_season or "", len(pool), loaded.label)
    rep.pizza = compute(row, POSITION_METRICS[p.position_group], pool)
    is_gk = p.position_group is Group.GK
    keys = [k for k, m in CATALOG.items() if (m.category is Category.GOALKEEPING) == is_gk
            or (is_gk and m.category is Category.PASSING)]
    rep.metrics = compute(row, keys, pool)
    cls = classify(rep.metrics)
    rep.strengths, rep.weaknesses = cls["strengths"], cls["weaknesses"]

    if p.stats_competition_id not in cfg.pool_leagues:
        rep.notes.append(f"His numbers come from the {p.stats_competition}, compared against a "
                         f"{rep.pool.leagues_label} pool. Leagues differ in level and style, so treat percentiles as indicative.")
    if rep.minutes is not None and rep.minutes < cfg.pool_min_minutes:
        rep.notes.append(f"Only {rep.minutes} league minutes this season (pool minimum {cfg.pool_min_minutes}): "
                         f"small sample, so percentiles can swing a lot.")


def _injuries(rep: Report) -> None:
    cfg = get_settings()
    ids = rep.ids
    if not ids.tm_id:
        rep.errors["injuries"] = "Couldn't match this player on Transfermarkt, so injury history is unavailable."
        rep.injury_summary = summarize(None, current_from_profile=rep.profile.injury)
        return
    try:
        raw = cached_json(f"transfermarkt:injuries:{ids.tm_id}", "transfermarkt", cfg.ttl_injuries,
                          lambda: [_injury_to_json(i) for i in transfermarkt.injuries(ids.tm_id, ids.tm_slug or "player")])
        rep.injuries = [_injury_from_json(d) for d in raw]
        rep.injury_summary = summarize(rep.injuries, current_from_profile=rep.profile.injury)
    except SourceError as exc:
        rep.errors["injuries"] = f"Transfermarkt unavailable right now ({exc})."
        rep.injury_summary = summarize(None, current_from_profile=rep.profile.injury)


def _injury_to_json(i: transfermarkt.Injury) -> dict:
    d = asdict(i)
    d["start"] = i.start.isoformat() if i.start else None
    d["end"] = i.end.isoformat() if i.end else None
    return d


def _injury_from_json(d: dict) -> transfermarkt.Injury:
    return transfermarkt.Injury(d["season"], d["injury"], _d(d.get("start")), _d(d.get("end")),
                                d.get("days"), d.get("games_missed"))


def _d(s):
    return date.fromisoformat(s) if s else None


# --------------------------------------------------------------------------- LLM
def build_payload(rep: Report) -> dict:
    """The only data the LLM sees. Numbers rounded the way the report displays them."""
    p = rep.profile

    def pt(x: Point) -> dict:
        return {"key": x.key, "metric": x.label, "category": x.category, "value": _r(x.value),
                "unit": x.unit, "percentile": round(x.percentile), "band": band(x.percentile),
                "pool_median": _r(x.pool_median)}

    return {
        "player": {
            "name": p.name, "age": p.age, "nationality": p.nationality, "club": p.club,
            "on_loan": p.on_loan, "position": p.position_label, "other_positions": p.other_positions,
            "preferred_foot": p.preferred_foot, "height_cm": p.height_cm,
            "market_value_eur_m": round(p.market_value_eur / 1e6, 1) if p.market_value_eur else None,
            "contract_until": p.contract_end.isoformat() if p.contract_end else None,
        },
        "season": {"competition": p.stats_competition, "season": p.stats_season, "minutes": rep.minutes},
        "comparison_pool": rep.pool.label() if rep.pool else None,
        "user_focus": rep.focus, "user_question": rep.focus_note,
        "strengths": [pt(x) for x in rep.strengths[:MAX_POINTS_TO_LLM]],
        "weaknesses": [pt(x) for x in rep.weaknesses[:MAX_POINTS_TO_LLM]],
        "all_metrics": [
            {"metric": r.metric.label, "category": r.metric.category.value, "value": _r(r.value),
             "unit": r.metric.unit or ("/90" if r.metric.kind.value == "count" else ""),
             "percentile": None if r.percentile is None else round(r.percentile),
             "band": band(r.percentile),
             **({"team_dependent": True} if r.metric.team_dependent else {})}
            for r in rep.metrics if r.value is not None
        ],
        "injuries": (rep.injury_summary.as_dict() if rep.injury_summary and rep.injury_summary.available
                     else {"available": False, "current": rep.profile.injury}),
        "notes": rep.notes,
    }


def _analysis(rep: Report) -> None:
    if not llm.available():
        rep.errors["analysis"] = "No GROQ_API_KEY configured, so the written analysis is skipped."
        return
    payload = build_payload(rep)
    user = prompts.analysis_user(payload)
    try:
        out = llm.chat_json(prompts.ANALYSIS_SYSTEM, user, max_tokens=3000)
        problems = prompts.revision_problems(check_analysis(out, payload), banned_phrases(out))
        if problems:   # one corrective retry; whatever is still wrong gets flagged below
            log.info("asking the model to revise: %s", problems)
            out = llm.chat_json(prompts.ANALYSIS_SYSTEM, user + "\n\n" + problems, max_tokens=3000,
                                temperature=0.2)
    except llm.LLMError as exc:
        rep.errors["analysis"] = f"The written analysis couldn't be generated ({exc})."
        return
    out = _normalize_text(out)
    # Keep only explanations for the points Python classified, in Python's order.
    given = {x.key for x in rep.strengths[:MAX_POINTS_TO_LLM]}, {x.key for x in rep.weaknesses[:MAX_POINTS_TO_LLM]}
    for section, keys in zip(("strengths", "weaknesses"), given):
        items = {i.get("key"): i.get("text", "") for i in out.get(section) or [] if isinstance(i, dict)}
        out[section] = {k: items[k] for k in keys if items.get(k)}
    rep.analysis = out
    rep.unverified_numbers = check_analysis(out, payload)
    rep.unverified_numbers += [f'"{p}"' for p in banned_phrases(out)]
    if rep.unverified_numbers:
        log.warning("LLM output still has unsupported numbers/wording: %s", rep.unverified_numbers)


def _r(v):
    return None if v is None else round(v, 2)


# Typographic characters some models emit that PDF base fonts and some mail clients can't draw.
_CHAR_FIX = str.maketrans({"‑": "-", "‐": "-", "‒": "-", " ": " ", " ": " ",
                           " ": " ", "​": ""})


def _normalize_text(obj):
    if isinstance(obj, str):
        return obj.translate(_CHAR_FIX)
    if isinstance(obj, dict):
        return {k: _normalize_text(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_normalize_text(v) for v in obj]
    return obj


BANDS = [(90, "elite"), (75, "very good"), (60, "above average"), (40, "average"),
         (25, "below average"), (11, "poor"), (0, "very poor")]


def band(percentile: float | None) -> str | None:
    """Fixed wording for a percentile, so the LLM can't stretch '29th' into 'bottom quartile'."""
    if percentile is None:
        return None
    return next(word for cutoff, word in BANDS if round(percentile) >= cutoff)


def format_eur(v: int | None) -> str:
    if not v:
        return "n/a"
    return f"€{v / 1e6:.1f}m" if v >= 1e6 else f"€{v / 1e3:.0f}k"


def league_name(league_id: int | None) -> str | None:
    return LEAGUE_NAMES.get(league_id) if league_id else None
