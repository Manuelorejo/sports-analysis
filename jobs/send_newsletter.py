"""Daily newsletter job (run by GitHub Actions at 07:00 UTC, or by hand).

    python -m jobs.send_newsletter --dry-run            # render today's issue to .cache/newsletter/, send nothing
    python -m jobs.send_newsletter --to me@example.com  # send today's issue to one address only (no DB writes)
    python -m jobs.send_newsletter                      # generate (or reuse) today's issue and send to subscribers

Exit codes: 0 ok / already sent, 1 nothing could be generated or every send failed,
2 configuration problem.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from scout.config import get_settings
from scout.newsletter.issue import build_emails, get_or_create_issue, send_issue
from scout.newsletter.picker import NoCandidate
from scout.newsletter.render import personalise, unsubscribe_url
from scout.newsletter.sender import EmailError, check_config, send_all
from scout.newsletter.store import get_store, normalize_email

log = logging.getLogger("send_newsletter")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="render only; no DB writes, no email")
    ap.add_argument("--to", help="send only to this address (test); no DB writes")
    ap.add_argument("--date", help="issue date YYYY-MM-DD (default: today, UTC)")
    ap.add_argument("--out", default=str(get_settings().cache_dir / "newsletter"), help="dry-run output folder")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    d = date.fromisoformat(a.date) if a.date else datetime.now(timezone.utc).date()
    store = get_store()

    test_to = None
    if a.to:
        test_to = normalize_email(a.to)
        if not test_to:
            log.error("--to is not a valid email address")
            return 2
    if not a.dry_run and check_config():
        log.error("email not configured, missing: %s", ", ".join(check_config()))
        return 2
    base = get_settings().app_base_url
    if not (a.dry_run or test_to) and ("localhost" in base or "127.0.0.1" in base):
        log.error("APP_BASE_URL is %s, so unsubscribe links wouldn't work for subscribers. "
                  "Set it to the deployed Streamlit URL.", base)
        return 2

    existing = store.get_issue(d)
    if existing and existing.status == "sent" and not (a.dry_run or test_to):
        log.info("issue for %s (%s) already sent to %d; nothing to do", d, existing.player_name, existing.sent_count)
        return 0

    try:
        gen = get_or_create_issue(d, store, persist=not (a.dry_run or test_to))
    except NoCandidate as exc:
        log.error("no player for %s: %s. Widen NEWSLETTER_LEAGUES / NEWSLETTER_MIN_MINUTES / "
                  "NEWSLETTER_MAX_AGE.", d, exc)
        return 1
    issue = gen.issue
    log.info("%s issue for %s: %s | %s", "stored" if gen.reused else "new", d, issue.player_name, issue.subject)
    if gen.content:
        c = gen.content
        log.info("written by %s, %d body words, guard flags: %s", c.written_by, c.body_words(), c.flags or "none")

    if a.dry_run:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        demo = "preview-token"
        (out / f"{d}.html").write_text(personalise(issue.html, demo), encoding="utf-8")
        (out / f"{d}.txt").write_text(personalise(issue.text_body, demo), encoding="utf-8")
        log.info("dry run: wrote %s and .txt (unsubscribe link points to %s)", out / f"{d}.html", unsubscribe_url(demo))
        return 0

    try:
        if test_to:
            results = send_all(build_emails(issue, [(test_to, None)]))
            err = results[0][1]
            log.info("test send: %s", f"failed: {err}" if err else "ok")
            return 1 if err else 0
        res = send_issue(issue, store)
    except EmailError as exc:
        log.error("%s", exc)
        return 2
    log.info("sent to %d subscribers, %d failed", res.sent, len(res.failed))
    for to, err in res.failed:
        log.warning("failed: %s… %s", to[:3], err)       # don't log full addresses in CI
    return 1 if res.failed and not res.sent else 0


if __name__ == "__main__":
    sys.exit(main())
