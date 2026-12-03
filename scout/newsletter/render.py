"""Render a newsletter issue as HTML + plain text, and personalise it per recipient.

The stored HTML is self-contained (chart as a data: URI) so the preview page can show
it as-is. Gmail and Outlook block data: images, so at send time the chart is moved to
an inline attachment referenced by `cid:` (see `to_cid`).
"""
from __future__ import annotations

import base64
import re
from pathlib import Path
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, select_autoescape

from scout.config import get_settings
from scout.newsletter.content import Content

UNSUB = "%%UNSUBSCRIBE_URL%%"
CHART_CID = "chart@onetowatch"
_DATA_PNG = re.compile(r"data:image/png;base64,([A-Za-z0-9+/=]+)")
_env = Environment(loader=FileSystemLoader(Path(__file__).resolve().parent.parent / "templates"),
                   autoescape=select_autoescape(["html"]), trim_blocks=False)


def render(c: Content) -> tuple[str, str]:
    cfg = get_settings()
    ctx = {"c": c, "newsletter_name": cfg.newsletter_name,
           "date_label": f"{c.issue_date:%A} {c.issue_date.day} {c.issue_date:%B %Y}",
           "chart_src": ("data:image/png;base64," + base64.b64encode(c.chart_png).decode()) if c.chart_png else None}
    html = _env.get_template("newsletter.html").render(**ctx)
    text = _env.get_template("newsletter.txt").render(**ctx)
    return html, re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def unsubscribe_url(token: str) -> str:
    return f"{get_settings().app_base_url.rstrip('/')}/unsubscribe?token={quote(token)}"


def personalise(body: str, token: str | None) -> str:
    return body.replace(UNSUB, unsubscribe_url(token) if token else "#")


def to_cid(html: str) -> tuple[str, dict[str, bytes]]:
    """Move the embedded chart into an inline attachment. Returns (html, {cid: png})."""
    images: dict[str, bytes] = {}

    def swap(m: re.Match) -> str:
        cid = CHART_CID if not images else f"img{len(images)}@onetowatch"
        images[cid] = base64.b64decode(m.group(1))
        return f"cid:{cid}"

    return _DATA_PNG.sub(swap, html), images
