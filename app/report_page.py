"""Streamlit page: on-demand scouting report."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from app import ui
from scout.charts.interactive import category_bars_plotly
from scout.db import get_id_store
from scout.export import chart_pngs, to_html, to_pdf
from scout.metrics import Category
from scout.report import ParsedRequest, Report, band, build_report, format_eur, parse_request
from scout.resolver import Resolver

FOCUS_TO_CATEGORY = {"attacking": Category.ATTACKING, "passing": Category.PASSING,
                     "possession": Category.POSSESSION, "defending": Category.DEFENDING,
                     "goalkeeping": Category.GOALKEEPING}
# Availability risk is a status, so it gets status colours, always next to the word.
RISK_COLOUR = {"low": "#1f9d55", "moderate": "#e08a00", "high": "#d64545"}
EXAMPLES = ["Full scouting report on Lamine Yamal", "Rodri, focus on his defending",
            "Kobbie Mainoo's passing", "Report on Désiré Doué"]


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


def _use_example() -> None:
    st.session_state.prompt_text = st.session_state.example
    st.session_state.example = None
    st.session_state.run_example = True


def render() -> None:
    ui.hero("Player scouting", "Scouting reports in plain English",
            "Ask for any player in Europe's top five leagues. You get percentile ranks against players in "
            "the same role, strengths and weaknesses, injury history and a written verdict.")

    with st.container(key="card_askbox"):
        with st.form("ask", border=False):
            c1, c2 = st.columns([5, 2], vertical_alignment="bottom")
            prompt = c1.text_input("Who do you want to scout?", placeholder="Full scouting report on …",
                                   key="prompt_text")
            go = c2.form_submit_button("Generate report", type="primary", icon=":material/search:",
                                       use_container_width=True)
        st.pills("Try", EXAMPLES, key="example", on_change=_use_example, label_visibility="collapsed")
    go = go or st.session_state.pop("run_example", False)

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
    ui.footer("Stats: FotMob (Opta). Injuries: Transfermarkt. Percentiles compare a player with others in the "
              "same role in the top five leagues this season. A personal, non-commercial project.")


# --------------------------------------------------------------------------- report view
def _render_report(rep: Report) -> None:
    p, a = rep.profile, rep.analysis or {}
    with st.container(key="card_player"):
        ui.player_card(p.name, p.photo_url, [
            (p.position_label, ""),
            (f"{p.club}{' (on loan)' if p.on_loan else ''}" if p.club else None, ""),
            (p.nationality, "plain"),
            (f"{p.preferred_foot.capitalize()} foot" if p.preferred_foot else None, "plain"),
            (f"{p.height_cm} cm" if p.height_cm else None, "plain"),
            (f"Also plays {', '.join(p.other_positions)}" if p.other_positions else None, "plain"),
            (f"Injured: {p.injury}" if p.injury else None, "alert"),
        ], a.get("headline"))
        ui.tiles([
            ("Age", str(p.age or "n/a"), None),
            ("Market value", format_eur(p.market_value_eur), None),
            ("Contract until", p.contract_end.strftime("%b %Y") if p.contract_end else "n/a", None),
            (f"{p.stats_competition or 'League'} minutes", f"{rep.minutes:,}" if rep.minutes else "n/a",
             p.stats_season),
        ])
    for n in rep.notes:
        st.info(n, icon=":material/info:")

    tabs = st.tabs([":material/donut_large: Overview", ":material/bar_chart: Stats",
                    ":material/thumbs_up_down: Strengths & weaknesses", ":material/healing: Injuries",
                    ":material/description: Summary", ":material/download: Export"])
    for tab, (key, fn) in zip(tabs, [("overview", _overview), ("stats", _stats), ("points", _points),
                                     ("injuries", _injuries), ("summary", _summary), ("export", _export)]):
        with tab, st.container(key=f"card_{key}"):
            fn(rep)


def _overview(rep: Report) -> None:
    if "percentiles" in rep.errors:
        st.warning(f"Percentiles unavailable: {rep.errors['percentiles']}")
        return
    pizza, _ = st.session_state.get("charts") or (None, None)
    if pizza:
        if rep.pool:
            st.caption(f"Percentile rank {rep.pool.label()}")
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
            st.markdown(f"#### {cat.value}" + (" :blue-badge[your focus]" if cat in focus_cats else ""))
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    with st.expander("Table view"):
        st.dataframe(pd.DataFrame([{
            "Category": r.metric.category.value, "Metric": r.metric.label,
            "Value": None if r.value is None else round(r.value, 2),
            "Unit": r.metric.unit or ("/90" if r.metric.kind.value == "count" else ""),
            "Percentile": None if r.percentile is None else round(r.percentile),
            "Band": band(r.percentile), "Pool median": None if r.pool_median is None else round(r.pool_median, 2),
        } for r in rep.metrics]), hide_index=True, use_container_width=True)


def _points(rep: Report) -> None:
    if "percentiles" in rep.errors:
        st.warning(f"Unavailable: {rep.errors['percentiles']}")
        return
    a = rep.analysis or {}
    l, r = st.columns(2, gap="medium")
    with l:
        ui.metric_cards("Strengths", "80th percentile or higher", rep.strengths, a.get("strengths") or {},
                        "No metric at or above the 80th percentile.")
    with r:
        ui.metric_cards("Weaknesses", "30th percentile or lower", rep.weaknesses, a.get("weaknesses") or {},
                        "No metric at or below the 30th percentile.")
    st.caption("Bars are coloured by category, as in the charts. The grey mark is the 50th percentile.")


def _injuries(rep: Report) -> None:
    s = rep.injury_summary
    if "injuries" in rep.errors:
        st.warning(rep.errors["injuries"])
    if not s or not s.available:
        if s and s.current:
            st.info(f"FotMob lists a current injury: {s.current}")
        return
    ui.tiles([
        ("Availability risk", s.risk.capitalize(), None),
        ("Days out", str(s.recent_days), f"{s.recent_seasons[-1]} to {s.recent_seasons[0]}"),
        ("Injuries", str(s.count), "career"),
        ("Games missed", str(s.total_games), "career"),
    ], dot={0: RISK_COLOUR.get(s.risk, "#999999")})
    st.caption(f"Risk rule: {s.risk_reason}. See README for how risk is rated.")
    if s.recurring:
        st.markdown("**Recurring:** " + " ".join(f":orange-badge[{x}]" for x in s.recurring))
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
    ui.text_blocks([
        (f"On your question{f' ({rep.focus_note})' if rep.focus_note else ''}", a.get("focus_answer")),
        ("Playing style", a.get("playing_style")),
        ("Best role", a.get("best_role")),
        ("System fit", a.get("system_fit")),
    ], verdict=a.get("verdict"))
    if rep.unverified_numbers:
        st.caption(f"⚠️ Automated check: the text mentions {', '.join(rep.unverified_numbers)}, which couldn't be "
                   "matched to the data. Trust the charts and tables over the prose.")
    st.caption("Written by an AI model from the numbers in this report. "
               "Strength/weakness labels and every figure are computed directly from the data.")


def _export(rep: Report) -> None:
    slug = rep.profile.name.lower().replace(" ", "-")
    if "exports" not in st.session_state:
        st.markdown("Download this report as a standalone web page or a PDF.")
        if st.button("Prepare downloads", icon=":material/download:"):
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
    c[0].download_button("Download HTML", html, icon=":material/html:", file_name=f"scouting-report-{slug}.html", mime="text/html",
                         use_container_width=True)
    if pdf:
        c[1].download_button("Download PDF", pdf, icon=":material/picture_as_pdf:", file_name=f"scouting-report-{slug}.pdf",
                             mime="application/pdf", use_container_width=True)
