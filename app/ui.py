"""Shared look for every page: global CSS plus small HTML building blocks.

Streamlit's own widgets keep their behaviour; this only dresses them (theme colours
and fonts live in .streamlit/config.toml) and adds a few static blocks (hero banner,
player card, stat tiles, metric cards) that Streamlit has no component for.
Every piece of outside text (player names, LLM prose) goes through `esc()`.
"""
from __future__ import annotations

from html import escape
from urllib.parse import quote

import streamlit as st

from scout.analytics.classify import Point, ordinal
from scout.charts.style import CATEGORY_COLORS
from scout.metrics import Category

BRAND = "#257de0"
NAVY = "#0b1d3a"
HEADING_FONT = "'Barlow Condensed', 'Inter', 'Segoe UI', sans-serif"

# Faint pitch markings for the hero banner: halfway line, centre circle, a penalty box.
_PITCH = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 600 240' preserveAspectRatio='xMaxYMid slice'>"
          "<g fill='none' stroke='white' stroke-opacity='.09' stroke-width='2'>"
          "<line x1='300' y1='-10' x2='300' y2='250'/><circle cx='300' cy='120' r='58'/>"
          "<circle cx='300' cy='120' r='3' fill='white' fill-opacity='.09'/>"
          "<rect x='498' y='40' width='110' height='160'/><rect x='560' y='82' width='50' height='76'/>"
          "<path d='M498 88 a40 40 0 0 0 0 64'/></g></svg>")
PITCH_URI = "data:image/svg+xml;utf8," + quote(_PITCH)


def esc(s) -> str:
    return escape("" if s is None else str(s))


CSS = f"""
<style>
:root {{
  --brand: {BRAND}; --navy: {NAVY}; --ink: #191919; --muted: #5b6578;
  --line: #e3e8f0; --card: #ffffff; --soft: #f4f6fa; --heading: {HEADING_FONT};
}}
/* page width + breathing room */
.block-container {{ padding-top: 4.6rem; padding-bottom: 4rem; max-width: 980px; }}
h1, h2, h3, h4 {{ font-family: var(--heading); letter-spacing: .01em; }}

/* hero banner */
.sx-hero {{
  position: relative; overflow: hidden; border-radius: 18px; padding: 30px 32px 28px;
  color: #fff; margin-bottom: 18px;
  background: url("{PITCH_URI}") right center / cover no-repeat,
              linear-gradient(120deg, var(--navy) 0%, #12345f 55%, #1d5aa8 100%);
  box-shadow: 0 10px 30px rgba(11,29,58,.18);
}}
.sx-kicker {{ font-size: 12px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase;
             color: #8cc0ff; margin-bottom: 6px; }}
.sx-hero h1 {{ color: #fff; font-size: 44px; line-height: 1.02; margin: 0 0 10px; padding: 0;
              font-family: var(--heading); font-weight: 700; }}
.sx-hero p {{ color: #d5e2f5; font-size: 16px; line-height: 1.55; margin: 0; max-width: 620px; }}

/* white cards: any container created with key="card_..." */
[class*="st-key-card"] {{
  background: var(--card); border: 1px solid var(--line) !important; border-radius: 16px;
  padding: 18px 20px 16px; box-shadow: 0 1px 2px rgba(16,24,40,.04), 0 6px 18px rgba(16,24,40,.05);
}}

/* player card */
.sx-player {{ display: flex; gap: 22px; align-items: center; flex-wrap: wrap; }}
.sx-photo {{ width: 104px; height: 104px; border-radius: 50%; object-fit: cover; background: #eef2f7;
            border: 4px solid #fff; box-shadow: 0 0 0 3px var(--brand); flex: none; }}
.sx-initials {{ display: flex; align-items: center; justify-content: center; color: var(--brand);
               font: 700 38px var(--heading); }}
.sx-name {{ font: 700 38px/1.05 var(--heading); color: var(--ink); margin: 0 0 8px; }}
.sx-chips {{ display: flex; gap: 6px; flex-wrap: wrap; }}
.sx-chip {{ font-size: 12.5px; font-weight: 600; padding: 3px 10px; border-radius: 999px;
           background: #eef4fd; color: #1b4f8f; white-space: nowrap; }}
.sx-chip.alert {{ background: #fdecec; color: #a12626; }}
.sx-chip.plain {{ background: var(--soft); color: var(--muted); }}
.sx-headline {{ margin: 16px 0 2px; padding: 10px 14px; border-left: 4px solid var(--brand);
               background: #f6f9fe; border-radius: 0 10px 10px 0; font-size: 16px; line-height: 1.5;
               color: #24324a; font-style: italic; }}

/* stat tiles */
.sx-tiles {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 14px 0 6px; }}
.sx-tile {{ background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px; }}
.sx-tile .l {{ font-size: 11.5px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); }}
.sx-tile .v {{ font: 700 28px/1.15 var(--heading); color: var(--ink); margin-top: 2px; }}
.sx-tile .s {{ font-size: 12.5px; color: var(--muted); }}
.sx-dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 7px; vertical-align: 3px; }}

/* metric cards (strengths / weaknesses) */
.sx-sec {{ font: 700 22px var(--heading); color: var(--ink); margin: 4px 0 0; }}
.sx-sub {{ font-size: 13px; color: var(--muted); margin-bottom: 10px; }}
.sx-metric {{ border: 1px solid var(--line); border-radius: 12px; padding: 11px 14px 12px; margin-bottom: 10px; background: #fff; }}
.sx-metric .top {{ display: flex; justify-content: space-between; gap: 10px; align-items: baseline; }}
.sx-metric .name {{ font-weight: 650; font-size: 15px; color: var(--ink); }}
.sx-metric .pct {{ font: 700 22px var(--heading); color: var(--ink); white-space: nowrap; }}
.sx-metric .pct small {{ font-size: 12px; color: var(--muted); font-family: inherit; }}
.sx-metric .meta {{ font-size: 12.5px; color: var(--muted); margin: 1px 0 8px; }}
.sx-bar {{ height: 8px; background: #edf0f5; border-radius: 99px; position: relative; overflow: hidden; }}
.sx-bar > span {{ position: absolute; left: 0; top: 0; bottom: 0; border-radius: 99px; }}
.sx-bar > i {{ position: absolute; left: 50%; top: -2px; bottom: -2px; width: 2px; background: #b8c0cc; }}
.sx-metric .why {{ font-size: 14px; line-height: 1.5; color: #333; margin-top: 9px; }}
.sx-empty {{ color: var(--muted); font-size: 14px; padding: 10px 0; }}

/* written summary blocks */
.sx-block {{ padding: 12px 0 14px; border-top: 1px solid var(--line); }}
.sx-block:first-child {{ border-top: 0; padding-top: 2px; }}
.sx-block .l {{ font-size: 11.5px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--brand); margin-bottom: 4px; }}
.sx-block .t {{ font-size: 15.5px; line-height: 1.65; color: #222; }}
.sx-block.verdict {{ background: #f6f9fe; border: 1px solid #d9e6f8; border-radius: 12px; padding: 14px 16px; margin-top: 6px; }}

/* feature list on the newsletter page */
.sx-feat {{ display: flex; gap: 12px; margin: 0 0 14px; }}
.sx-feat .i {{ flex: none; width: 34px; height: 34px; border-radius: 10px; background: #eef4fd; display: flex;
              align-items: center; justify-content: center; font-size: 17px; }}
.sx-feat b {{ display: block; font-size: 15px; color: var(--ink); }}
.sx-feat span {{ font-size: 14px; color: var(--muted); line-height: 1.45; }}

/* tabs as pills (Streamlit 1.68 markup: role=tablist > data-testid=stTab) */
[data-testid="stTabs"] [role="tablist"] {{ gap: 6px; flex-wrap: wrap; overflow: visible !important;
                                          border: 0 !important; box-shadow: none !important; padding-bottom: 4px; }}
[data-testid="stTab"] {{ background: #fff !important; border: 1px solid var(--line) !important;
                        border-radius: 999px !important; padding: 6px 14px !important; height: auto !important;
                        box-shadow: none !important; margin: 0 !important; }}
[data-testid="stTab"]:hover {{ border-color: #b9c6da !important; }}
[data-testid="stTab"][aria-selected="true"] {{ background: var(--navy) !important; border-color: var(--navy) !important; }}
[data-testid="stTab"][aria-selected="true"] * {{ color: #fff !important; }}
[data-testid="stTab"]::before, [data-testid="stTab"]::after {{ display: none !important; }}
[data-testid="stTabsScrollRight"], [data-testid="stTabsScrollLeft"] {{ display: none !important; }}
[data-testid="stTabs"] [role="tablist"]::after, [data-testid="stTabs"] [class*="SelectionIndicator"] {{ display: none !important; }}

/* form: big search box */
[class*="st-key-askbox"] input {{ font-size: 16px; padding: 12px 14px; }}
[class*="st-key-askbox"] button {{ min-height: 46px; }}

.sx-foot {{ margin-top: 40px; padding-top: 16px; border-top: 1px solid var(--line); font-size: 12.5px; color: var(--muted); }}

@media (max-width: 640px) {{
  .sx-hero {{ padding: 22px 20px; }} .sx-hero h1 {{ font-size: 34px; }}
  .sx-tiles {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .sx-name {{ font-size: 30px; }} .sx-photo {{ width: 84px; height: 84px; }}
}}
</style>
"""


def inject_css() -> None:
    st.html(CSS)


def hero(kicker: str, title: str, text: str) -> None:
    st.html(f'<div class="sx-hero"><div class="sx-kicker">{esc(kicker)}</div>'
            f'<h1>{esc(title)}</h1><p>{text}</p></div>')


def chips(items: list[tuple[str, str]]) -> str:
    """items: (text, style) with style "", "plain" or "alert"."""
    return '<div class="sx-chips">' + "".join(
        f'<span class="sx-chip {s}">{esc(t)}</span>' for t, s in items if t) + "</div>"


def player_card(name: str, photo_url: str | None, chip_items: list[tuple[str, str]],
                headline: str | None) -> None:
    if photo_url:
        photo = f'<img class="sx-photo" src="{esc(photo_url)}" alt="{esc(name)}">'
    else:
        initials = "".join(w[0] for w in name.split()[:2]).upper()
        photo = f'<div class="sx-photo sx-initials">{esc(initials)}</div>'
    head = f'<div class="sx-headline">{esc(headline)}</div>' if headline else ""
    st.html(f'<div class="sx-player">{photo}<div style="flex:1;min-width:220px">'
            f'<div class="sx-name">{esc(name)}</div>{chips(chip_items)}</div></div>{head}')


def tiles(items: list[tuple[str, str, str | None]], dot: dict[int, str] | None = None) -> None:
    """items: (label, value, sub). dot: index -> colour for a status dot before the value."""
    dot = dot or {}
    cells = "".join(
        f'<div class="sx-tile"><div class="l">{esc(l)}</div><div class="v">'
        + (f'<span class="sx-dot" style="background:{dot[i]}"></span>' if i in dot else "")
        + f'{esc(v)}</div>' + (f'<div class="s">{esc(s)}</div>' if s else "") + "</div>"
        for i, (l, v, s) in enumerate(items))
    st.html(f'<div class="sx-tiles">{cells}</div>')


def _cat_colour(cat: str) -> str:
    try:
        return CATEGORY_COLORS[Category(cat)]
    except (ValueError, KeyError):
        return BRAND


def metric_cards(title: str, sub: str, points: list[Point], texts: dict, empty: str) -> None:
    cards = []
    for p in points:
        pct = round(p.percentile)
        value = f"{p.value:.1f}%" if p.unit == "%" else f"{p.value:.2f}{p.unit}"
        median = "" if p.pool_median is None else (
            f" · pool median {p.pool_median:.1f}%" if p.unit == "%" else f" · pool median {p.pool_median:.2f}")
        why = texts.get(p.key)
        cards.append(
            f'<div class="sx-metric"><div class="top"><span class="name">{esc(p.label)}</span>'
            f'<span class="pct">{pct}<small>{esc(ordinal(pct)[len(str(pct)):])} pct</small></span></div>'
            f'<div class="meta">{esc(p.category)} · {esc(value)}{esc(median)}</div>'
            f'<div class="sx-bar" title="dash = 50th percentile"><span style="width:{max(pct, 2)}%;'
            f'background:{_cat_colour(p.category)}"></span><i></i></div>'
            + (f'<div class="why">{esc(why)}</div>' if why else "") + "</div>")
    body = "".join(cards) or f'<div class="sx-empty">{esc(empty)}</div>'
    st.html(f'<div class="sx-sec">{esc(title)}</div><div class="sx-sub">{esc(sub)}</div>{body}')


def text_blocks(blocks: list[tuple[str, str]], verdict: str | None = None) -> None:
    html = "".join(f'<div class="sx-block"><div class="l">{esc(l)}</div><div class="t">{esc(t)}</div></div>'
                   for l, t in blocks if t)
    if verdict:
        html += f'<div class="sx-block verdict"><div class="l">Verdict</div><div class="t">{esc(verdict)}</div></div>'
    st.html(html)


def features(items: list[tuple[str, str, str]]) -> None:
    st.html("".join(f'<div class="sx-feat"><div class="i">{i}</div><div><b>{esc(t)}</b>'
                    f'<span>{esc(d)}</span></div></div>' for i, t, d in items))


def footer(text: str) -> None:
    st.html(f'<div class="sx-foot">{text}</div>')
