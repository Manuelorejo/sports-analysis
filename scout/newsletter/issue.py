"""Create (or reuse) the issue for a date, and send it.

An issue row is written as soon as it's generated (status "draft"). That claims the
player (fotmob_id is UNIQUE) and means the preview page and the send job show and
send exactly the same text, even though the LLM isn't deterministic.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date

from scout.newsletter.content import Content, build_content
from scout.newsletter.picker import pick_player
from scout.newsletter.render import personalise, render, to_cid, unsubscribe_url
from scout.newsletter.sender import Email, send_all
from scout.newsletter.store import Issue, NewsletterStore

log = logging.getLogger(__name__)


@dataclass
class Generated:
    issue: Issue
    content: Content | None      # None when the issue was loaded from storage
    reused: bool


def get_or_create_issue(d: date, store: NewsletterStore, *, persist: bool = True, repo=None) -> Generated:
    existing = store.get_issue(d)
    if existing:
        return Generated(existing, None, True)
    pick = pick_player(d, store, repo=repo)
    content = build_content(pick, d)
    html, text = render(content)
    issue = Issue(d, content.fotmob_id, content.player_name, content.subject, html, text)
    if persist:
        stored = store.save_issue(issue)
        if stored is not issue:              # someone else saved first: use theirs
            return Generated(stored, None, True)
    return Generated(issue, content, False)


def build_emails(issue: Issue, recipients: list[tuple[str, str | None]]) -> list[Email]:
    """recipients: (email, unsubscribe token or None for a test send)."""
    html, images = to_cid(issue.html)
    return [Email(to, issue.subject, personalise(html, tok), personalise(issue.text_body, tok), images,
                  unsubscribe_url(tok) if tok else None) for to, tok in recipients]


@dataclass
class SendResult:
    sent: int
    failed: list[tuple[str, str]]


def send_issue(issue: Issue, store: NewsletterStore) -> SendResult:
    subs = store.active_subscribers()
    if not subs:
        log.warning("no active subscribers; marking the issue sent with 0 recipients")
        store.mark_issue(issue.issue_date, "sent", 0)
        return SendResult(0, [])
    results = send_all(build_emails(issue, [(s.email, s.unsubscribe_token) for s in subs]))
    failed = [(to, err) for to, err in results if err]
    sent = len(results) - len(failed)
    # "sent" once anyone received it, so a re-run doesn't email those people twice.
    store.mark_issue(issue.issue_date, "sent" if sent else "failed", sent)
    return SendResult(sent, failed)
