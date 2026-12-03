"""Streamlit page: subscribe to the daily newsletter and preview today's issue."""
from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st
import streamlit.components.v1 as components

from app import ui
from scout.config import get_settings
from scout.newsletter.issue import get_or_create_issue
from scout.newsletter.picker import NoCandidate
from scout.newsletter.render import personalise
from scout.newsletter.store import get_store, normalize_email


@st.cache_data(ttl=1800, show_spinner=False)
def _todays_issue(day: str) -> dict:
    """Generate (and store) today's issue once; every visitor sees the same one."""
    from datetime import date  # noqa: PLC0415

    gen = get_or_create_issue(date.fromisoformat(day), get_store(), persist=True)
    i = gen.issue
    return {"player": i.player_name, "subject": i.subject, "html": i.html, "text": i.text_body, "status": i.status}


def render() -> None:
    cfg = get_settings()
    ui.hero("Daily newsletter", cfg.newsletter_name,
            f"One young player, age {cfg.newsletter_max_age} or under, from Europe's top leagues. "
            "It lands in your inbox every morning. Two-minute read, free, unsubscribe any time.")

    left, right = st.columns([6, 5], gap="large")
    with left:
        ui.features([
            ("⚽", "One player a day", "Picked from the youngest regulars in the Premier League, LaLiga, "
                                      "Bundesliga, Serie A and Ligue 1. Never the same player twice."),
            ("📊", "The numbers behind him", "Percentile ranks against established players in his role, "
                                            "with a chart of his full profile."),
            ("👀", "What to watch for", "The things to look out for the next time he plays."),
        ])
    with right, st.container(key="card_subscribe"):
        st.markdown("#### Get it in your inbox")
        with st.form("subscribe", clear_on_submit=True, border=False):
            email = st.text_input("Email address", placeholder="you@example.com")
            ok = st.form_submit_button("Subscribe", type="primary", icon=":material/mail:",
                                       use_container_width=True)
        st.caption("Sent at 07:00 UTC. Your address is only used for this newsletter.")
    if ok:
        addr = normalize_email(email)
        if not addr:
            st.error("That doesn't look like an email address.")
        else:
            try:
                outcome = get_store().subscribe(addr)
            except Exception:
                st.error("Couldn't save your subscription right now. Please try again later.")
            else:
                st.success({"subscribed": "You're subscribed. The next issue arrives tomorrow morning.",
                            "resubscribed": "Welcome back, you're subscribed again.",
                            "already": "You're already subscribed."}[outcome])

    st.markdown("### Today's issue")
    day = datetime.now(timezone.utc).date().isoformat()
    if not st.toggle("Show today's newsletter", value=False):
        st.caption("The issue is generated the first time someone opens it (about 30 seconds), "
                   "then stored, so the 07:00 UTC email is identical.")
        return
    with st.spinner("Picking today's player and writing the issue…"):
        try:
            issue = _todays_issue(day)
        except NoCandidate as exc:
            st.warning(f"No eligible player today: {exc}")
            return
        except Exception as exc:
            st.error(f"Couldn't build today's issue ({type(exc).__name__}: {exc}).")
            return
    st.caption(f"**Subject:** {issue['subject']} · status: {issue['status']}")
    with st.container(key="card_preview"):
        components.html(personalise(issue["html"], None), height=1900, scrolling=True)
    with st.expander("Plain-text version"):
        st.text(personalise(issue["text"], None))
