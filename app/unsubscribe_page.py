"""Hidden Streamlit page behind every newsletter's unsubscribe link: /unsubscribe?token=..."""
from __future__ import annotations

import streamlit as st

from scout.config import get_settings
from scout.newsletter.store import get_store


def render() -> None:
    name = get_settings().newsletter_name
    st.title(f"Unsubscribe from {name}")
    token = st.query_params.get("token", "")
    if not token:
        st.info("This page is opened from the unsubscribe link at the bottom of each newsletter.")
        return
    if st.session_state.get("unsubscribed") == token:
        st.success("You've been unsubscribed. You won't get any more emails.")
        return
    # A button (not an automatic action on page load) so link scanners in mail
    # clients can't unsubscribe people just by fetching the URL.
    if st.button("Confirm unsubscribe", type="primary"):
        try:
            email = get_store().unsubscribe(token)
        except Exception:
            st.error("Something went wrong. Please try again in a minute.")
            return
        if email:
            st.session_state.unsubscribed = token
            st.success("You've been unsubscribed. You won't get any more emails.")
        else:
            st.warning("This link isn't valid any more. You may already be unsubscribed.")
