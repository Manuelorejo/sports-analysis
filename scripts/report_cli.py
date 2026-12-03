"""Generate a full report from the command line (same pipeline as the Streamlit app).

    python -m scripts.report_cli "Full scouting report on Lamine Yamal"
    python -m scripts.report_cli "Is Wirtz injury prone?" --html out.html
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from scout.db import get_id_store
from scout.report import build_report, parse_request
from scout.resolver import Resolver


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt")
    ap.add_argument("--html", help="also write the HTML export here")
    ap.add_argument("--pdf", help="also write the PDF export here")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO if a.v else logging.WARNING)

    parsed = parse_request(a.prompt)
    print("parsed:", parsed)
    res = Resolver(get_id_store()).resolve(parsed.player or "", club_hint=parsed.club)
    if res.status != "resolved":
        print(res.status, [(c.name, c.club) for c in res.candidates], res.warnings)
        return
    rep = build_report(res, parsed)
    print("errors:", rep.errors)
    print("notes:", rep.notes)
    print("pool:", rep.pool.label() if rep.pool else None)
    print("strengths:", [s.describe() for s in rep.strengths])
    print("weaknesses:", [w.describe() for w in rep.weaknesses])
    print("injuries:", rep.injury_summary and rep.injury_summary.as_dict())
    print("unverified numbers:", rep.unverified_numbers)
    print(json.dumps(rep.analysis, indent=1, ensure_ascii=False))
    if a.html or a.pdf:
        from scout.export import to_html, to_pdf
        if a.html:
            Path(a.html).write_text(to_html(rep), encoding="utf-8")
            print("wrote", a.html)
        if a.pdf:
            Path(a.pdf).write_bytes(to_pdf(rep))
            print("wrote", a.pdf)


if __name__ == "__main__":
    main()
