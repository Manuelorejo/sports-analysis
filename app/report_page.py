"""Streamlit page: on-demand scouting report."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from scout.analytics.classify import Point
from scout.charts.interactive import category_bars_plotly
from scout.db import get_id_store
from scout.export import chart_pngs, to_html, to_pdf
from scout.metrics import Category
from scout.report import ParsedRequest, Report, band, build_report, format_eur, parse_request
from scout.resolver import Resolver

FOCUS_TO_CATEGORY = {"attacking": Category.ATTACKING, "passing": Category.PASSING,
                     "possession": Category.POSSESSION, "defending": Category.DEFENDING,
                     "goalkeeping": Category.GOALKEEPING}
RISK_ICON = {"low": "🟢", "moderate": "🟠", "high": "🔴"}


@st.cache_resource
def resolver() -> Resolver:
    return Resolver(get_id_store())


def _generate(res, parsed: ParsedRequest) -> None:
    with st.status(f"Building report on {res.profile.name}…", expanded=False) as status:
        status.update(label="Computing percentiles, fetching injuries, writing analysis…")
        rep = build_report(res, parsed)
        status.update(label="Drawing charts…")
        st.session_state.report = rep
        st.session_state.charts = chart_pngs(rep)
        st.session_state.pop("exports", None)
        status.update(label=f"Report on {rep.profile.name} ready", state="complete")


def render() -> None:
    st.title("Scouting report")
    st.caption("Ask for any player, e.g. *Full scouting report on Lamine Yamal* or "
               "*Rodri from Barcelona, focus on his defending*.")

    with st.form("ask", border=False):
        prompt = st.text_input("Request", placeholder="Full scouting report on …", label_visibility="collapsed")
        go = st.form_submit_button("Generate report", type="primary")

    if go and prompt.strip():
        for k in ("report", "charts", "exports", "candidates"):
            st.session_state.pop(k, None)
        with st.spinner("Reading your request…"):
            parsed = parse_request(prompt)
        if not parsed.player:
            st.warning("I couldn't find a player's name in that request. Try *Report on <player name>*.")
            return
        st.session_state.parsed = parsed
        with st.spinner(f"Finding {parsed.player}…"):
            res = resolver().resolve(parsed.player, club_hint=parsed.club)
        if res.status == "not_found":
            st.error(" ".join(res.warnings) or f"No player matching '{parsed.player}'.")
            return
        if res.status == "ambiguous":
            st.session_state.candidates = res.candidates
        else:
            _generate(res, parsed)

    # Ambiguous name: let the user pick, then build.
    if st.session_state.get("candidates"):
        parsed = st.session_state.parsed
        cands = st.session_state.candidates
        st.info(f"More than one player matches **{parsed.player}**. Which one did you mean?")
        choice = st.radio("Player", cands, format_func=lambda c: f"{c.name} ({c.club or 'no club'})",
                          label_visibility="collapsed")
        if st.button("Use this player", type="primary"):
            with st.spinner(f"Loading {choice.name}…"):
                res = resolver().resolve_id(choice.fotmob_id, query=parsed.player, confirmed=True)
            st.session_state.pop("candidates", None)
            if res.status != "resolved":
                st.error(" ".join(res.warnings))
                return
            _generate(res, parsed)
            st.rerun()   # redraw without the picker

    rep: Report | None = st.session_state.get("report")
    if rep:
        _render_report(rep)


# --------------------------------------------------------------------------- report view
def _render_report(rep: Report) -> None:
    p, a = rep.profile, rep.analysis or {}
    st.divider()
    left, right = st.columns([1, 4], vertical_alignment="center")
    left.image(p.photo_url, width=120)
    with right:
        st.subheader(p.name)
        st.caption(f"{p.position_label or ''} · {p.club or ''}{' (on loan)' if p.on_loan else ''}")
        if a.get("headline"):
            st.markdown(f"**{a['headline']}**")

    c = st.columns(4)
    c[0].metric("Age", p.age or "n/a")
    c[1].metric("Market value", format_eur(p.market_value_eur))
    c[2].metric("Contract until", p.contract_end.strftime("%b %Y") if p.contract_end else "n/a")
    c[3].metric(f"{p.stats_competition or 'League'} mins", rep.minutes or "n/a")
    st.caption(" · ".join(x for x in [
        p.nationality, f"{p.preferred_foot} foot" if p.preferred_foot else None,
        f"{p.height_cm} cm" if p.height_cm else None,
        f"also plays {', '.join(p.other_positions)}" if p.other_positions else None,
        f"Currently injured: {p.injury}" if p.injury else None] if x))
    for n in rep.notes:
        st.info(n)

    tabs = st.tabs(["Overview", "Stats by category", "Strengths & weaknesses", "Injuries", "Scouting summary", "Export"])
    with tabs[0]:
        _overview(rep)
    with tabs[1]:
        _stats(rep)
    with tabs[2]:
        _points(rep)
    with tabs[3]:
        _injuries(rep)
    with tabs[4]:
        _summary(rep)
    with tabs[5]:
        _export(rep)


def _overview(rep: Report) -> None:
    if "percentiles" in rep.errors:
        st.warning(f"Percentiles unavailable: {rep.errors['percentiles']}")
        return
    pizza, _ = st.session_state.get("charts") or (None, None)
    if pizza:
        st.image(pizza, use_container_width=True)
    else:
        st.info("Not enough metrics with percentiles to draw the pizza chart.")


def _stats(rep: Report) -> None:
    if "percentiles" in rep.errors:
        st.warning(f"Percentiles unavailable: {rep.errors['percentiles']}")
        return
    st.caption(f"Percentile rank {rep.pool.label()}. Hover a bar for the pool median. Per-90 unless shown as %.")
    cats = list(dict.fromkeys(r.metric.category for r in rep.metrics if r.percentile is not None))
    focus_cats = [FOCUS_TO_CATEGORY[f] for f in rep.focus if f in FOCUS_TO_CATEGORY]
    cats = [c for c in focus_cats if c in cats] + [c for c in cats if c not in focus_cats]
    for cat in cats:
        fig = category_bars_plotly(rep.metrics, cat, rep.pool.label())
        if fig:
            st.markdown(f"**{cat.value}**" + (" · your focus" if cat in focus_cats else ""))
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    with st.expander("Table view"):
        st.dataframe(pd.DataFrame([{
            "Category": r.metric.category.value, "Metric": r.metric.label,
            "Value": None if r.value is None else round(r.value, 2),
            "Unit": r.metric.unit or ("/90" if r.metric.kind.value == "count" else ""),
            "Percentile": None if r.percentile is None else round(r.percentile),
            "Band": band(r.percentile), "Pool median": None if r.pool_median is None else round(r.pool_median, 2),
        } for r in rep.metrics]), hide_index=True, use_container_width=True)


def _point_list(points: list[Point], texts: dict, empty: str) -> None:
    if not points:
        st.caption(empty)
    for pt in points:
        st.markdown(f"**{pt.describe()}**" + (f"  \n{texts[pt.key]}" if texts.get(pt.key) else ""))


def _points(rep: Report) -> None:
    if "percentiles" in rep.errors:
        st.warning(f"Unavailable: {rep.errors['percentiles']}")
        return
    a = rep.analysis or {}
    l, r = st.columns(2)
    with l:
        st.markdown("#### Strengths")
        st.caption("80th percentile or higher")
        _point_list(rep.strengths, a.get("strengths") or {}, "No metric at or above the 80th percentile.")
    with r:
        st.markdown("#### Weaknesses")
        st.caption("30th percentile or lower")
        _point_list(rep.weaknesses, a.get("weaknesses") or {}, "No metric at or below the 30th percentile.")


def _injuries(rep: Report) -> None:
    s = rep.injury_summary
    if "injuries" in rep.errors:
        st.warning(rep.errors["injuries"])
    if not s or not s.available:
        if s and s.current:
            st.info(f"FotMob lists a current injury: {s.current}")
        return
    c = st.columns(4)
    c[0].metric("Availability risk", f"{RISK_ICON.get(s.risk, '')} {s.risk}")
    c[1].metric(f"Days out ({s.recent_seasons[-1]}–{s.recent_seasons[0]})", s.recent_days)
    c[2].metric("Injuries (career)", s.count)
    c[3].metric("Games missed (career)", s.total_games)
    st.caption(f"Risk rule: {s.risk_reason}. See README for how risk is rated.")
    if s.recurring:
        st.markdown(f"**Recurring:** {', '.join(s.recurring)}")
    if rep.analysis and rep.analysis.get("injury_summary"):
        st.write(rep.analysis["injury_summary"])
    if rep.injuries:
        st.dataframe(pd.DataFrame([{
            "Season": i.season, "Injury": i.injury, "From": i.start, "Until": i.end or "ongoing",
            "Days": "" if i.days is None else i.days,
            "Games missed": "" if i.games_missed is None else i.games_missed} for i in rep.injuries]),
            hide_index=True, use_container_width=True)
    else:
        st.caption("No injuries recorded on Transfermarkt.")


def _summary(rep: Report) -> None:
    if "analysis" in rep.errors:
        st.warning(rep.errors["analysis"])
        return
    a = rep.analysis or {}
    if a.get("focus_answer"):
        st.markdown(f"**On your question{f' ({rep.focus_note})' if rep.focus_note else ''}:** {a['focus_answer']}")
    st.markdown(f"**Playing style.** {a.get('playing_style', '')}")
    st.markdown(f"**Best role:** {a.get('best_role', '')}")
    st.markdown(f"**System fit.** {a.get('system_fit', '')}")
    st.markdown(f"**Verdict.** {a.get('verdict', '')}")
    if rep.unverified_numbers:
        st.caption(f"⚠️ Automated check: the text mentions {', '.join(rep.unverified_numbers)}, which couldn't be "
                   "matched to the data. Trust the charts and tables over the prose.")
    st.caption("Written by an AI model from the numbers in this report. "
               "Strength/weakness labels and every figure are computed directly from the data.")


def _export(rep: Report) -> None:
    slug = rep.profile.name.lower().replace(" ", "-")
    if "exports" not in st.session_state:
        if st.button("Prepare downloads"):
            with st.spinner("Rendering HTML and PDF…"):
                charts = st.session_state.get("charts")
                html = to_html(rep, charts=charts)
                try:
                    pdf = to_pdf(rep, charts=charts)
                except Exception as exc:  # PDF is a nice-to-have; HTML always works
                    pdf = None
                    st.warning(f"PDF export failed ({exc}); the HTML version is available.")
                st.session_state.exports = (html, pdf)
            st.rerun()
        return
    html, pdf = st.session_state.exports
    c = st.columns(2)
    c[0].download_button("Download HTML", html, file_name=f"scouting-report-{slug}.html", mime="text/html",
                         use_container_width=True)
    if pdf:
        c[1].download_button("Download PDF", pdf, file_name=f"scouting-report-{slug}.pdf",
                             mime="application/pdf", use_container_width=True)
