"""Streamlit page: subscribe to the daily newsletter and preview today's issue."""
from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st
import streamlit.components.v1 as components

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
    st.title(cfg.newsletter_name)
    st.write(f"One young player (age {cfg.newsletter_max_age} or under) from Europe's top leagues, every morning: "
             "who he is, what makes him special, and the numbers behind it. Two-minute read, free, "
             "unsubscribe any time.")

    with st.form("subscribe", clear_on_submit=True, border=True):
        email = st.text_input("Email address", placeholder="you@example.com")
        ok = st.form_submit_button("Subscribe", type="primary")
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

    st.divider()
    st.subheader("Preview today's issue")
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
    components.html(personalise(issue["html"], None), height=1900, scrolling=True)
    with st.expander("Plain-text version"):
        st.text(personalise(issue["text"], None))
