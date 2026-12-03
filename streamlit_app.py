"""Streamlit entry point (Streamlit Community Cloud looks for this file name)."""
import logging
from pathlib import Path

import streamlit as st

ASSETS = Path(__file__).parent / "app" / "assets"
st.set_page_config(page_title="ScoutLab", page_icon=str(ASSETS / "icon.svg"), layout="centered")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

from app import newsletter_page, report_page, ui, unsubscribe_page  # noqa: E402

st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))
ui.inject_css()
st.navigation([
    st.Page(report_page.render, title="Scouting report", icon=":material/analytics:", url_path="report", default=True),
    st.Page(newsletter_page.render, title="One to Watch", icon=":material/mail:", url_path="newsletter"),
    # Reached only through the link in each email, so it's not in the menu.
    st.Page(unsubscribe_page.render, title="Unsubscribe", url_path="unsubscribe", visibility="hidden"),
], position="top").run()
