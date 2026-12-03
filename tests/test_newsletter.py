import copy
from datetime import date

import pytest

from scout.config import get_settings
from scout.db import PoolRow, SqlitePoolRepo
from scout.llm import client as llm
from scout.newsletter import content as C
from scout.newsletter import issue as I
from scout.newsletter import picker as P
from scout.newsletter import render as R
from scout.newsletter import sender as S
from scout.newsletter.store import Issue, MemoryStore, normalize_email
from scout.sources import fotmob
from scout.sources.http import SourceError

DAY = date(2026, 12, 3)


# ---------------------------------------------------------------- fixtures
@pytest.fixture
def players(load):
    return {p.id: p for p in (fotmob.parse_player(load(f"fotmob_player_{n}.json"))
                              for n in ("lamine_yamal", "rodri", "florian_wirtz"))}


@pytest.fixture
def yamal(players):
    return next(p for p in players.values() if p.name == "Lamine Yamal")


@pytest.fixture
def winger_pool(yamal):
    from scout.analytics.per90 import metric_row
    base = metric_row(yamal)
    repo = SqlitePoolRepo()
    repo.upsert([PoolRow("2026/2027", 5000 + i, f"W{i}", "Club", 87, "LaLiga", 83, "W", None, 24, 1500,
                         {k: (v * (0.3 + i * 0.02) if v is not None else None) for k, v in base.items()})
                 for i in range(40)])
    return repo


@pytest.fixture
def env(players, winger_pool):
    """Everything pick_player needs, offline. Every player listed with 1,500 LaLiga minutes."""
    calls = []

    def get_player(pid):
        calls.append(pid)
        return players[pid]

    def minutes_for(lg):
        return [{"player_id": pid, "minutes": 1500} for pid in players] if lg == 87 else []

    return {"repo": winger_pool, "get_player": get_player, "minutes_for": minutes_for, "calls": calls}


def _pick(store, env, day=DAY):
    return P.pick_player(day, store, repo=env["repo"], get_player=env["get_player"], minutes_for=env["minutes_for"])


# ---------------------------------------------------------------- store
def test_normalize_email():
    assert normalize_email("  Me@Example.COM ") == "me@example.com"
    assert normalize_email("not-an-email") is None and normalize_email("") is None


def test_memory_store_subscribe_cycle():
    s = MemoryStore()
    assert s.subscribe("a@b.co") == "subscribed" and s.subscribe("a@b.co") == "already"
    token = s.subscribers["a@b.co"].unsubscribe_token
    assert s.unsubscribe("wrong") is None
    assert s.unsubscribe(token) == "a@b.co" and s.active_subscribers() == []
    assert s.subscribe("a@b.co") == "resubscribed" and len(s.active_subscribers()) == 1


def test_save_issue_first_writer_wins():
    s = MemoryStore()
    a = Issue(DAY, 1, "A", "s", "<p>", "t")
    assert s.save_issue(a) is a and s.save_issue(Issue(DAY, 2, "B", "s", "<p>", "t")) is a
    assert s.featured_ids() == {1}


# ---------------------------------------------------------------- picker
def test_age_on():
    assert P.age_on(date(2005, 6, 3), date(2026, 6, 2)) == 20
    assert P.age_on(date(2005, 6, 3), date(2026, 6, 3)) == 21


def test_candidate_ids_filters_and_survives_a_failing_league():
    def minutes_for(lg):
        if lg == 1:
            raise SourceError("fotmob", "HTTP 503")
        return [{"player_id": 10, "minutes": 900}, {"player_id": 11, "minutes": 100}, {"player_id": 12, "minutes": 600}]
    assert P.candidate_ids([1, 2], 450, exclude={12}, minutes_for=minutes_for) == [10]


def test_pick_skips_too_old_and_is_deterministic(env, yamal):
    a = _pick(MemoryStore(), env)
    assert a.report.profile.name == "Lamine Yamal"          # Rodri and Wirtz are over 21
    assert P.MIN_STANDOUTS <= len(a.standouts) <= P.MAX_STANDOUTS
    assert all(r.percentile >= P.STANDOUT_AT and not r.metric.team_dependent for r in a.standouts)
    assert _pick(MemoryStore(), env).report.profile.id == a.report.profile.id


def test_pick_never_repeats(env, yamal):
    store = MemoryStore()
    store.save_issue(Issue(date(2026, 1, 1), yamal.id, yamal.name, "s", "h", "t"))
    with pytest.raises(P.NoCandidate):
        _pick(store, env)


def test_pick_respects_max_age(env, monkeypatch):
    monkeypatch.setattr(get_settings(), "newsletter_max_age", 15)
    with pytest.raises(P.NoCandidate):
        _pick(MemoryStore(), env)


def test_birth_dates_are_cached_between_runs(env):
    _pick(MemoryStore(), env)
    first = len(env["calls"])
    _pick(MemoryStore(), env)
    # Second run: too-old players are rejected from the cached birth date, only the winner is fetched.
    assert len(env["calls"]) - first == 1


def test_standouts_spread_across_categories(env):
    pick = _pick(MemoryStore(), env)
    cats = [r.metric.category for r in pick.standouts]
    good_cats = {r.metric.category for r in pick.report.pizza if (r.percentile or 0) >= P.STANDOUT_AT}
    assert len(set(cats)) == min(len(cats), len(good_cats))


# ---------------------------------------------------------------- content + render
def test_template_content_without_llm(env):
    pick = _pick(MemoryStore(), env)
    c = C.build_content(pick, DAY)
    assert c.written_by == "template" and c.flags == []
    assert c.chart_png[:8] == b"\x89PNG\r\n\x1a\n"
    assert [s.key for s in c.stats] == [r.metric.key for r in pick.standouts]
    assert ("Age", "19") in c.facts


def test_payload_units_are_spelled_out(env):
    payload = C.build_payload(_pick(MemoryStore(), env), DAY)
    for m in payload["standouts"] + payload["other_strong_numbers"]:
        assert m["unit"] in ("%", "per 90", "") and "/90" not in m["as_written"]
    assert payload["player"]["age"] == 19 and payload["small_sample"] is False


def test_llm_content_retry_and_flags(env, monkeypatch):
    pick = _pick(MemoryStore(), env)
    keys = [r.metric.key for r in pick.standouts]
    draft = {"subject": "Lamine Yamal: the 99 problem", "preheader": "p",
             "intro": "He scored 23 goals.", "special": ["short"],
             "stats": [{"key": k, "text": "Good."} for k in keys] + [{"key": "made_up", "text": "x"}],
             "watch_for": "Watch‑him."}
    calls = []

    def fake(system, user, **k):
        calls.append(user)
        return copy.deepcopy(draft)

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_json", fake)
    c = C.build_content(pick, DAY)
    assert len(calls) == 2 and "23" in calls[1] and "words" in calls[1]     # numbers + length both flagged
    assert "23" in c.flags and c.written_by == "llm"
    assert "‑" not in c.watch_for and len(c.stats) == len(keys)


def test_render_html_and_text(env):
    c = C.build_content(_pick(MemoryStore(), env), DAY)
    html, text = R.render(c)
    assert "Lamine Yamal" in html and "data:image/png;base64," in html and R.UNSUB in html
    assert "<" not in text and R.UNSUB in text and c.stats[0].label in text
    assert "Thursday 3 December 2026" in html
    assert 150 <= C.word_count(text) <= 450


def test_personalise_and_cid():
    html = f'<img src="data:image/png;base64,iVBORw0KGgo="><a href="{R.UNSUB}">x</a>'
    out, images = R.to_cid(R.personalise(html, "abc123"))
    assert out.startswith(f'<img src="cid:{R.CHART_CID}"') and images[R.CHART_CID].startswith(b"\x89PNG")
    assert "unsubscribe?token=abc123" in out


# ---------------------------------------------------------------- sending
@pytest.fixture
def email_cfg(monkeypatch):
    cfg = get_settings()
    for k, v in {"email_from": "One to Watch <me@example.com>", "smtp_user": "me@example.com",
                 "smtp_password": "x", "email_provider": "smtp", "resend_api_key": "re_test"}.items():
        monkeypatch.setattr(cfg, k, v)
    return cfg


def test_check_config(monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "email_from", None)
    monkeypatch.setattr(cfg, "smtp_password", None)
    monkeypatch.setattr(cfg, "email_provider", "smtp")
    assert {"EMAIL_FROM", "SMTP_PASSWORD"} <= set(S.check_config())
    with pytest.raises(S.EmailError):
        S.send_all([])


def test_mime_has_text_html_inline_chart_and_unsubscribe(email_cfg):
    e = S.Email("you@example.com", "Hi", '<img src="cid:chart@onetowatch">', "plain",
                {"chart@onetowatch": b"\x89PNG..."}, "https://app/unsubscribe?token=t")
    msg = S.build_mime(e)
    assert msg["List-Unsubscribe"] == "<https://app/unsubscribe?token=t>"
    types = [p.get_content_type() for p in msg.walk()]
    assert types[:2] == ["multipart/alternative", "text/plain"] and "multipart/related" in types
    img = next(p for p in msg.walk() if p.get_content_type() == "image/png")
    assert img["Content-ID"] == "<chart@onetowatch>"


def test_resend_payload_inline_image(email_cfg):
    body = S.resend_payload(S.Email("you@example.com", "Hi", "<p>", "t", {"chart@onetowatch": b"png"}, "u"))
    assert body["attachments"][0]["content_id"] == "chart@onetowatch"
    assert body["headers"]["List-Unsubscribe"] == "<u>" and body["to"] == ["you@example.com"]


# ---------------------------------------------------------------- issue flow
def test_issue_is_stored_once_and_reused(env, monkeypatch):
    monkeypatch.setattr(I, "pick_player", lambda d, store, repo=None: _pick(store, env, d))
    store = MemoryStore()
    first = I.get_or_create_issue(DAY, store)
    again = I.get_or_create_issue(DAY, store)
    assert not first.reused and again.reused and again.issue is first.issue
    assert first.issue.status == "draft" and store.featured_ids() == {first.issue.fotmob_id}
    dry = I.get_or_create_issue(date(2026, 12, 4), MemoryStore(), persist=False)
    assert dry.issue.issue_date == date(2026, 12, 4)


def test_send_issue_personalises_and_marks_sent(monkeypatch):
    store = MemoryStore()
    for a in ("a@x.co", "b@x.co"):
        store.subscribe(a)
    issue = store.save_issue(Issue(DAY, 1, "P", "Subj", f'<a href="{R.UNSUB}">u</a>', f"u: {R.UNSUB}"))
    sent = []

    def fake_send(emails):
        sent.extend(emails)
        return [(e.to, None if e.to.startswith("a") else "550 mailbox unavailable") for e in emails]

    monkeypatch.setattr(I, "send_all", fake_send)
    res = I.send_issue(issue, store)
    assert res.sent == 1 and res.failed == [("b@x.co", "550 mailbox unavailable")]
    assert store.get_issue(DAY).status == "sent" and store.get_issue(DAY).sent_count == 1
    tokens = {s.email: s.unsubscribe_token for s in store.subscribers.values()}
    for e in sent:
        assert f"token={tokens[e.to]}" in e.html and f"token={tokens[e.to]}" in e.text
        assert R.UNSUB not in e.html


def test_send_issue_with_no_subscribers():
    store = MemoryStore()
    issue = store.save_issue(Issue(DAY, 1, "P", "S", "h", "t"))
    assert I.send_issue(issue, store).sent == 0 and store.get_issue(DAY).status == "sent"


# ---------------------------------------------------------------- job
def test_job_dry_run_writes_files(env, monkeypatch, tmp_path):
    from jobs import send_newsletter as J
    store = MemoryStore()
    monkeypatch.setattr(J, "get_store", lambda: store)
    monkeypatch.setattr(I, "pick_player", lambda d, s, repo=None: _pick(s, env, d))
    assert J.main(["--dry-run", "--date", "2026-12-03", "--out", str(tmp_path)]) == 0
    html = (tmp_path / "2026-12-03.html").read_text(encoding="utf-8")
    assert "Lamine Yamal" in html and R.UNSUB not in html
    assert store.issues == {}                                # dry run writes nothing


def test_job_refuses_to_send_without_email_config(monkeypatch):
    from jobs import send_newsletter as J
    monkeypatch.setattr(get_settings(), "email_from", None)
    monkeypatch.setattr(J, "get_store", lambda: MemoryStore())
    assert J.main(["--date", "2026-12-03"]) == 2


def test_job_refuses_localhost_unsubscribe_links(monkeypatch, email_cfg):
    from jobs import send_newsletter as J
    monkeypatch.setattr(email_cfg, "app_base_url", "http://localhost:8501")
    monkeypatch.setattr(J, "get_store", lambda: MemoryStore())
    assert J.main(["--date", "2026-12-03"]) == 2


def test_job_skips_already_sent(monkeypatch, email_cfg):
    from jobs import send_newsletter as J
    monkeypatch.setattr(email_cfg, "app_base_url", "https://scout.streamlit.app")
    store = MemoryStore()
    store.save_issue(Issue(DAY, 1, "P", "S", "h", "t", status="sent", sent_count=3))
    monkeypatch.setattr(J, "get_store", lambda: store)
    monkeypatch.setattr(J, "get_or_create_issue", lambda *a, **k: pytest.fail("should not regenerate"))
    assert J.main(["--date", "2026-12-03"]) == 0
