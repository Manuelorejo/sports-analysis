"""Email delivery: SMTP (e.g. Gmail with an app password) or Resend's HTTP API.

One message per recipient, because every email carries that subscriber's own
unsubscribe link (and Resend's batch endpoint doesn't allow inline images).
Limits to keep in mind: Gmail ~500 recipients/day; Resend free plan 100 emails/day.
"""
from __future__ import annotations

import base64
import logging
import smtplib
import ssl
import time
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import make_msgid

import requests

from scout.config import get_settings

log = logging.getLogger(__name__)
RESEND_URL = "https://api.resend.com/emails"


class EmailError(RuntimeError):
    pass


@dataclass
class Email:
    to: str
    subject: str
    html: str
    text: str
    images: dict[str, bytes] = field(default_factory=dict)    # cid -> PNG
    unsubscribe_url: str | None = None


def check_config() -> list[str]:
    """Names of missing settings for the configured provider ([] = ready)."""
    cfg = get_settings()
    missing = [] if cfg.email_from else ["EMAIL_FROM"]
    if cfg.email_provider == "resend":
        missing += [] if cfg.resend_api_key else ["RESEND_API_KEY"]
    elif cfg.email_provider == "smtp":
        missing += [n for n, v in (("SMTP_USER", cfg.smtp_user), ("SMTP_PASSWORD", cfg.smtp_password)) if not v]
    else:
        missing.append("EMAIL_PROVIDER (smtp or resend)")
    return missing


def build_mime(e: Email) -> EmailMessage:
    cfg = get_settings()
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = e.subject, cfg.email_from, e.to
    msg["Message-ID"] = make_msgid(domain=(cfg.email_from or "x@local").split("@")[-1].strip("> "))
    if cfg.email_reply_to:
        msg["Reply-To"] = cfg.email_reply_to
    if e.unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{e.unsubscribe_url}>"
    msg.set_content(e.text)
    msg.add_alternative(e.html, subtype="html")
    html_part = msg.get_payload()[1]
    for cid, png in e.images.items():
        html_part.add_related(png, "image", "png", cid=f"<{cid}>", filename=cid.split("@")[0] + ".png")
    return msg


def _send_smtp(emails: list[Email]) -> list[tuple[str, str | None]]:
    cfg = get_settings()
    results: list[tuple[str, str | None]] = []
    ctx = ssl.create_default_context()
    if cfg.smtp_port == 465:
        server = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, context=ctx, timeout=30)
    else:
        server = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=30)
        server.starttls(context=ctx)
    try:
        server.login(cfg.smtp_user, cfg.smtp_password)
        for e in emails:
            try:
                server.send_message(build_mime(e))
                results.append((e.to, None))
            except smtplib.SMTPException as exc:
                results.append((e.to, str(exc)))
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailError("SMTP login failed: for Gmail, use an app password, not your account password") from exc
    finally:
        try:
            server.quit()
        except Exception:
            pass
    return results


def resend_payload(e: Email) -> dict:
    cfg = get_settings()
    body = {"from": cfg.email_from, "to": [e.to], "subject": e.subject, "html": e.html, "text": e.text}
    if cfg.email_reply_to:
        body["reply_to"] = cfg.email_reply_to
    if e.unsubscribe_url:
        body["headers"] = {"List-Unsubscribe": f"<{e.unsubscribe_url}>"}
    if e.images:
        body["attachments"] = [{"filename": cid.split("@")[0] + ".png", "content": base64.b64encode(png).decode(),
                                "content_id": cid} for cid, png in e.images.items()]
    return body


def _send_resend(emails: list[Email]) -> list[tuple[str, str | None]]:
    cfg = get_settings()
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {cfg.resend_api_key}"
    results: list[tuple[str, str | None]] = []
    for e in emails:
        err = None
        for attempt in range(3):
            r = s.post(RESEND_URL, json=resend_payload(e), timeout=30)
            if r.status_code == 429 and "quota" not in r.text:
                time.sleep(float(r.headers.get("retry-after", 1)) + attempt)
                continue
            err = None if r.ok else f"HTTP {r.status_code}: {r.text[:200]}"
            break
        else:
            err = "rate limited"
        results.append((e.to, err))
        if err and "quota" in err:
            log.error("Resend quota exhausted; stopping")
            results += [(x.to, "not attempted (quota)") for x in emails[len(results):]]
            break
        time.sleep(0.15)          # stay under 10 requests/second
    return results


def send_all(emails: list[Email]) -> list[tuple[str, str | None]]:
    """Send each email; returns (recipient, error or None). Raises EmailError on config/login problems."""
    missing = check_config()
    if missing:
        raise EmailError(f"email not configured, missing: {', '.join(missing)}")
    provider = get_settings().email_provider
    return _send_resend(emails) if provider == "resend" else _send_smtp(emails)
