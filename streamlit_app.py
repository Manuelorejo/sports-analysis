"""Streamlit entry point (Streamlit Community Cloud looks for this file name)."""
import logging

import streamlit as st

st.set_page_config(page_title="Scouting reports", page_icon="⚽", layout="centered")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

from app import newsletter_page, report_page, unsubscribe_page  # noqa: E402

st.navigation([
    st.Page(report_page.render, title="Scouting report", icon="📋", url_path="report", default=True),
    st.Page(newsletter_page.render, title="Newsletter", icon="✉️", url_path="newsletter"),
    # Reached only through the link in each email, so it's not in the menu.
    st.Page(unsubscribe_page.render, title="Unsubscribe", url_path="unsubscribe", visibility="hidden"),
]).run()
