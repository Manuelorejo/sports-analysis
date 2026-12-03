"""Turn a picked player into newsletter text + chart.

Python chooses the player, the standout stats and every number; the LLM only writes
the prose around them (same guard as the full report: unknown numbers and invented
ranking words trigger one corrective retry). Without a Groq key, or if the model
fails, a plain template text is used so the issue still goes out.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from scout.analytics.classify import ordinal
from scout.analytics.percentiles import MetricResult
from scout.charts.profile import profile_bars
from scout.charts.style import fmt_value, to_png
from scout.config import get_settings
from scout.llm import client as llm
from scout.llm import prompts
from scout.llm.guard import banned_phrases, check_analysis
from scout.newsletter.picker import Pick, age_on
from scout.report import _normalize_text, _r, band, format_eur

log = logging.getLogger(__name__)
MAX_CONTEXT = 4


@dataclass
class StatLine:
    key: str
    label: str
    value: str
    percentile: int
    band: str
    text: str

    @property
    def suffix(self) -> str:
        return ordinal(self.percentile)[len(str(self.percentile)):]


@dataclass
class Content:
    issue_date: date
    player_name: str
    fotmob_id: int
    subject: str
    preheader: str
    intro: str
    special: list[str]
    stats: list[StatLine]
    watch_for: str
    facts: list[tuple[str, str]]          # profile basics shown as a small table
    pool_label: str
    photo_url: str | None
    chart_png: bytes | None
    written_by: str = "llm"               # "llm" | "template"
    flags: list[str] = field(default_factory=list)   # guard findings left after the retry

    def body_words(self) -> int:
        return word_count(self.intro, *self.special, *(s.text for s in self.stats), self.watch_for)


def word_count(*parts: str) -> int:
    return sum(len((p or "").split()) for p in parts)


def _unit(r: MetricResult) -> str:
    """Spelled out for the model: "%" = a success rate, "per 90" = a count per 90 minutes."""
    return r.metric.unit or ("per 90" if r.metric.kind.value == "count" else "")


def build_payload(pick: Pick, issue_date: date) -> dict:
    rep, p = pick.report, pick.report.profile
    cfg = get_settings()

    def m(r: MetricResult) -> dict:
        return {"key": r.metric.key, "metric": r.metric.label, "category": r.metric.category.value,
                "value": _r(r.value), "unit": _unit(r),
                "as_written": fmt_value(r.value, r.metric.unit, r.metric.kind.value).replace("/90", " per 90"),
                "percentile": round(r.percentile),
                "band": band(r.percentile), "pool_median": _r(r.pool_median)}

    keys = {r.metric.key for r in pick.standouts}
    context = [r for r in sorted(rep.pizza, key=lambda r: -(r.percentile or 0))
               if r.metric.key not in keys and (r.percentile or 0) >= 60 and not r.metric.team_dependent]
    return {
        "player": {"name": p.name, "age": age_on(p.birth_date, issue_date) if p.birth_date else p.age,
                   "nationality": p.nationality, "club": p.club, "on_loan": p.on_loan,
                   "position": p.position_label, "preferred_foot": p.preferred_foot, "height_cm": p.height_cm},
        "season": {"competition": p.stats_competition, "season": p.stats_season, "minutes": rep.minutes},
        "comparison_pool": rep.pool.label() if rep.pool else None,
        "small_sample": (rep.minutes or 0) < cfg.pool_min_minutes,
        "standouts": [m(r) for r in pick.standouts],
        "other_strong_numbers": [m(r) for r in context[:MAX_CONTEXT]],
    }


def _facts(pick: Pick, issue_date: date) -> list[tuple[str, str]]:
    p, rep = pick.report.profile, pick.report
    age = age_on(p.birth_date, issue_date) if p.birth_date else p.age
    rows = [("Age", str(age) if age is not None else None),
            ("Club", f"{p.club}{' (on loan)' if p.on_loan else ''}" if p.club else None),
            ("Position", p.position_label),
            ("Nationality", p.nationality),
            ("Foot", p.preferred_foot.capitalize() if p.preferred_foot else None),
            ("Height", f"{p.height_cm} cm" if p.height_cm else None),
            ("Market value", format_eur(p.market_value_eur) if p.market_value_eur else None),
            (f"{p.stats_competition or 'League'} minutes", str(rep.minutes) if rep.minutes else None)]
    return [(k, v) for k, v in rows if v]


def _template_text(payload: dict) -> dict:
    """Plain, factual fallback when the LLM is unavailable."""
    pl, s, std = payload["player"], payload["season"], payload["standouts"]
    first = pl["name"]
    where = f"{pl['club']} in the {s['competition']}" if pl.get("club") else f"the {s['competition']}"
    intro = (f"Today's young player is {pl['name']}, a {pl['age']}-year-old {pl['position'] or 'player'} "
             f"at {where}. He has played {s['minutes']} league minutes this season.")
    special = [
        f"Measured against {payload['comparison_pool']}, most of them older and more established, "
        f"{first} already stands out in {len(std)} areas that matter for his position.",
        "Percentiles show where a player ranks in that group: the 50th is the middle of the pack, "
        "the 90th or higher is elite." + (" His minutes are still limited, so treat these numbers as "
                                          "an early read." if payload["small_sample"] else ""),
    ]
    stats = [{"key": x["key"], "text": f"{x['band'].capitalize()} for his position."} for x in std]
    return {"subject": f"{pl['name']}: today's one to watch",
            "preheader": f"{pl['age']}, {pl['position'] or 'player'}, {pl['club'] or s['competition']}",
            "intro": intro, "special": special, "stats": stats,
            "watch_for": f"Next time {pl['club'] or 'his team'} play, watch how often he gets involved "
                         f"in the areas above."}


def _write(payload: dict) -> tuple[dict, str, list[str]]:
    if not llm.available():
        return _template_text(payload), "template", []
    system, user = prompts.newsletter_system(), prompts.newsletter_user(payload)
    try:
        out = llm.chat_json(system, user, max_tokens=2500, temperature=0.6)
        words = word_count(out.get("intro", ""), *(out.get("special") or []),
                           *(i.get("text", "") for i in out.get("stats") or [] if isinstance(i, dict)),
                           out.get("watch_for", ""))
        problems = prompts.newsletter_problems(check_analysis(out, payload), banned_phrases(out), words)
        if problems:
            log.info("asking the model to revise the newsletter: %s", problems)
            out = llm.chat_json(system, user + "\n\n" + problems, max_tokens=2500, temperature=0.3)
    except llm.LLMError as exc:
        log.warning("newsletter text fell back to the template: %s", exc)
        return _template_text(payload), "template", []
    out = _normalize_text(out)
    flags = check_analysis(out, payload) + [f'"{b}"' for b in banned_phrases(out)]
    return out, "llm", flags


def build_content(pick: Pick, issue_date: date) -> Content:
    rep, p = pick.report, pick.report.profile
    payload = build_payload(pick, issue_date)
    out, by, flags = _write(payload)
    if flags:
        log.warning("newsletter text still has unsupported numbers/wording: %s", flags)

    texts = {i.get("key"): i.get("text", "") for i in out.get("stats") or [] if isinstance(i, dict)}
    stats = [StatLine(r.metric.key, r.metric.label, fmt_value(r.value, r.metric.unit, r.metric.kind.value),
                      round(r.percentile), band(r.percentile), texts.get(r.metric.key, ""))
             for r in pick.standouts]
    chart = None
    try:
        fig = profile_bars(rep.pizza, p.name, rep.pool.label(), {r.metric.key for r in pick.standouts})
        chart = to_png(fig, dpi=170)
    except Exception as exc:   # a missing chart shouldn't stop the issue
        log.warning("newsletter chart failed: %s", exc)

    special = out.get("special") or []
    if isinstance(special, str):
        special = [special]
    return Content(
        issue_date=issue_date, player_name=p.name, fotmob_id=p.id,
        subject=(out.get("subject") or f"{p.name}: today's one to watch")[:90],
        preheader=(out.get("preheader") or "")[:140],
        intro=out.get("intro", ""), special=[s for s in special if s], stats=stats,
        watch_for=out.get("watch_for", ""), facts=_facts(pick, issue_date),
        pool_label=rep.pool.label(), photo_url=p.photo_url, chart_png=chart, written_by=by, flags=flags)
