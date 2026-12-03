"""Export a Report as a self-contained HTML file (charts + photo inlined) or a PDF."""
from __future__ import annotations

import base64
import io
import logging
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from scout.charts.bars import category_bars
from scout.charts.pizza import pizza_chart
from scout.charts.style import to_png
from scout.report import Report, format_eur

log = logging.getLogger(__name__)
_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                   autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)


def chart_pngs(rep: Report) -> tuple[bytes | None, bytes | None]:
    """(pizza, bars) PNG bytes, or None for a chart that can't be drawn."""
    if rep.pool is None:
        return None, None
    p = rep.profile
    sub = f"{p.position_label} · {p.club} · age {p.age} · {rep.minutes} {p.stats_competition} mins"
    pizza = bars = None
    try:
        pizza = to_png(pizza_chart(rep.pizza, p.name, sub, rep.pool.label()))
    except ValueError as exc:
        log.info("no pizza: %s", exc)
    try:
        bars = to_png(category_bars(rep.metrics, p.name, rep.pool.label()))
    except ValueError as exc:
        log.info("no bars: %s", exc)
    return pizza, bars


def _data_uri(png: bytes | None, mime: str = "image/png") -> str | None:
    return f"data:{mime};base64,{base64.b64encode(png).decode()}" if png else None


def _photo(rep: Report) -> str | None:
    from scout.sources.http import SourceError, session  # noqa: PLC0415

    try:
        r = session().get(rep.profile.photo_url, timeout=15, expire_after=7 * 86400)
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
            return _data_uri(r.content, r.headers["content-type"].split(";")[0])
    except (SourceError, OSError, Exception) as exc:  # a missing photo never blocks an export
        log.info("photo unavailable: %s", exc)
    return None


def _png_size(png: bytes) -> tuple[int, int]:
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def _fit_width(png: bytes | None, max_w: int = 470, max_h: int = 690) -> int:
    """Width (pt) that keeps a chart within one A4 page's printable area."""
    if not png:
        return max_w
    w, h = _png_size(png)
    return int(min(max_w, max_h * w / h))


def category_pngs(rep: Report) -> list[bytes]:
    """One bar chart per category: a single tall chart is unreadable once shrunk onto an A4 page."""
    if rep.pool is None:
        return []
    out = []
    for cat in dict.fromkeys(r.metric.category for r in rep.metrics if r.percentile is not None):
        out.append(to_png(category_bars(rep.metrics, rep.profile.name, rep.pool.label(), categories=[cat])))
    return out


def to_html(rep: Report, *, pdf: bool = False, charts: tuple[bytes | None, bytes | None] | None = None) -> str:
    pizza, bars = charts or chart_pngs(rep)
    bar_list = category_pngs(rep) if pdf else []
    return _env.get_template("report.html").render(
        r=rep, p=rep.profile, a=rep.analysis, inj=rep.injury_summary,
        market_value=format_eur(rep.profile.market_value_eur),
        pizza=_data_uri(pizza), bars=None if pdf else _data_uri(bars), photo=_photo(rep), pdf=pdf,
        bar_list=[(_data_uri(b), _fit_width(b, max_w=500, max_h=330)) for b in bar_list],
    )


def to_pdf(rep: Report, charts: tuple[bytes | None, bytes | None] | None = None) -> bytes:
    from xhtml2pdf import pisa  # noqa: PLC0415

    out = io.BytesIO()
    result = pisa.CreatePDF(to_html(rep, pdf=True, charts=charts), dest=out, encoding="utf-8")
    if result.err:
        raise RuntimeError(f"PDF rendering failed ({result.err} errors)")
    return out.getvalue()
