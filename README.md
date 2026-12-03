# Football Scouting Report Generator

A Streamlit app that writes data-driven scouting reports on any player, and a daily
newsletter featuring a young player. Personal, non-commercial project.

**Status:** all 5 stages built. Deployment steps below.

| Stage | Scope | State |
|---|---|---|
| 1 | GOAL API client, FotMob + Transfermarkt scrapers, caching, player resolver | done |
| 2 | Supabase schema, comparison-pool job, percentile engine, charts | done |
| 3 | LLM analysis + full report in Streamlit | done |
| 4 | Newsletter + email + subscribers | done |
| 5 | GitHub Actions + deployment | done |

## Setup (local)

Requires Python 3.11+.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env    # then fill in the keys
.venv\Scripts\python -m pytest -q
```

Try the resolver against live sources:

```powershell
.venv\Scripts\python -m scripts.resolve_cli "Lamine Yamal" "Bukayo Saka" "Rodri" "Florian Wirtz"
.venv\Scripts\python -m scripts.resolve_cli --club Inter "Martinez"
```

Build (or top up) the comparison pool, then draw sample charts:

```powershell
.venv\Scripts\python -m jobs.build_pool                           # ~45 min for the top 5 leagues
.venv\Scripts\python -m jobs.build_pool --leagues 47 --max-requests 40   # quick trial
.venv\Scripts\python -m scripts.chart_demo "Lamine Yamal"         # writes PNGs to .cache/charts/
```

## Supabase setup

1. Create a free project at supabase.com.
2. SQL editor → paste and run `supabase/migrations/001_init.sql`.
3. Project settings → API keys: copy the **Project URL** into `SUPABASE_URL` and the
   **secret** key (`sb_secret_…`) into `SUPABASE_SECRET_KEY`. A legacy
   `service_role` key in `SUPABASE_KEY` works too. Every table has row-level
   security on with no policies, so only the secret key can read or write, and it is
   only ever used server-side (Streamlit's Python process and GitHub Actions). This was
   verified live: the publishable key sees 0 rows and can't insert.
4. If you built a pool locally before adding Supabase, copy it across with
   `python -m scripts.push_local_to_supabase`.

Without Supabase settings, everything falls back to local SQLite files in `.cache/`
(`pool.sqlite`, `ids.sqlite`). That's fine for development, but Streamlit Cloud
loses those files on restart.

| Table | Holds |
|---|---|
| `players`, `player_aliases` | cross-source id mapping + remembered search terms |
| `http_cache` | parsed profiles/injuries that must survive restarts |
| `pool_players` | one row per pool player per season: league, position group, minutes, metrics (JSON) |
| `pool_runs` | log of pool builds (status, requests, errors) |
| `subscribers`, `newsletter_issues` | newsletter (stage 4) |

Generate a report from the command line, or run the app:

```powershell
.venv\Scripts\python -m scripts.report_cli "Full scouting report on Lamine Yamal" --html --pdf
.venv\Scripts\python -m streamlit run streamlit_app.py      # http://localhost:8501
```

Newsletter (see "The daily newsletter" below):

```powershell
.venv\Scripts\python -m jobs.send_newsletter --dry-run               # writes .cache/newsletter/<date>.html/.txt
.venv\Scripts\python -m jobs.send_newsletter --to you@example.com    # real email to one address, nothing stored
.venv\Scripts\python -m jobs.send_newsletter                         # today's issue to all subscribers
```

## Environment variables

| Variable | Needed for | Notes |
|---|---|---|
| `GOAL_API_KEY` | optional cross-reference ids | free plan = 1,000 requests/day |
| `GROQ_API_KEY` | request parsing + written analysis | must be in `.env` (or `st.secrets`): Streamlit doesn't see a key set only in your shell. Without it the report still builds, minus the prose |
| `GROQ_MODEL` / `GROQ_FAST_MODEL` | LLM | defaults `openai/gpt-oss-120b` / `openai/gpt-oss-20b` |
| `SUPABASE_URL` (or `NEXT_PUBLIC_SUPABASE_URL`) | storage | project URL |
| `SUPABASE_SECRET_KEY` (or `SUPABASE_KEY`) | storage | server-side secret key; never the publishable key |
| `APP_BASE_URL` | unsubscribe links | public Streamlit URL, e.g. `https://<app>.streamlit.app` |
| `EMAIL_PROVIDER` | newsletter | `smtp` (default) or `resend` |
| `EMAIL_FROM` | newsletter | e.g. `One to Watch <you@gmail.com>`; with Gmail it must be your Gmail address |
| `SMTP_USER` / `SMTP_PASSWORD` | `smtp` provider | Gmail address + a Google **app password** (needs 2-step verification) |
| `SMTP_HOST` / `SMTP_PORT` | `smtp` provider | default `smtp.gmail.com` / `465` |
| `RESEND_API_KEY` | `resend` provider | needs a domain verified in Resend |
| `EMAIL_REPLY_TO` | optional | |
| `NEWSLETTER_MAX_AGE` / `NEWSLETTER_MIN_MINUTES` | newsletter | default 21 / 450 |
| `MIN_DELAY_SECONDS` | scraping | per-host gap between real requests, default 2.5 |
| `GOAL_API_RESERVE` | GOAL API | stop calling when this many requests are left today, default 50 |

Locally these come from `.env`; on Streamlit Cloud from `st.secrets`; in GitHub
Actions from repository secrets.

## Data sources (what was found in testing, Dec 2026)

| Source | Used for | How | Reliability |
|---|---|---|---|
| **FotMob** | search, profile, detailed position, all season stats incl. xG/xA, comparison pool | search JSON; player page's embedded `__NEXT_DATA__` JSON; league stat lists on `data.fotmob.com` | good; data is from Opta |
| **Transfermarkt** | injury history | HTML search + injuries table (paginated) | good, plain `requests` |
| **GOAL API** | optional id cross-reference only | REST, bearer token | **poor for scouting** (see below) |
| WhoScored | fallback profile | not implemented; FotMob hasn't failed | — |

**Why GOAL API is not the stats source.** It was the original plan, but tests on the
free plan showed: player statistics have no season filter; `minutes` is null or 0;
`passesAccuracy` is a count, not a percentage; national-team appearances are a
separate "player" (searching "Lamine Yamal" only finds his Spain record); and club
squads are incomplete (Barcelona's squad lists 23 entries without Yamal, Pedri or
Raphinha, but with two coaches). Percentiles built on that would be misleading.
FotMob provides consistent, league-scoped Opta numbers for both the player and the
comparison pool, which is what percentiles need.

**Scraping etiquette.** Realistic User-Agent, at least 2.5 s between real requests to
the same host, retries with exponential backoff (honouring `Retry-After`), and an
on-disk cache (`.cache/http_cache.sqlite`) so a repeat lookup costs nothing.
TTLs: 24 h stats, 7 days profiles and searches, 14 days injuries. If a cached copy
has expired and the site is down, the stale copy is served.

Each source fails independently: a `SourceError` from one source turns into a
"section unavailable" warning, never a crashed report.

## Player resolution

Names are messy across sites (accents, one-word names, namesakes). The resolver:

1. Searches FotMob and scores each hit on name similarity (accent-insensitive)
   plus FotMob's popularity score, with a bonus if you give a club hint.
2. If the top two are within 10 points, e.g. "Martinez", it returns the
   candidates so the UI can ask you which one you mean. "Reece James" resolves straight
   to the Chelsea player because the Sheffield Wednesday namesake is far less popular.
3. With the chosen FotMob profile (club, age), it finds the matching Transfermarkt
   and GOAL API records: 60% name, 40% club, plus/minus for an exact or wrong age.
   GOAL API national-team records are skipped.
4. Saves the id mapping and the query alias, so the next lookup needs no search.
   Mappings are re-checked after 30 days or when the player's club changes.

## Positions (football background)

Percentiles only mean something against players who do the same job, so each player
is placed in one of eight groups: GK, CB (centre-back), FB (full-back / wing-back),
DM (defensive midfielder, the shield in front of the defence), CM (box-to-box /
central midfielder), AM (the "No. 10" behind the striker), W (winger), ST (striker).

FotMob encodes a position as a pitch-grid code (`row*10 + column`), so a player's
group follows from where they actually line up. For example, Mukiele 32 → FB,
van Dijk 36 → CB, Palmer 85 → AM, Barcola 107 (wide forward) → W, Haaland 115 → ST.
See `scout/positions.py`.

## Percentiles

**The pool.** Players in the same position group, from the configured leagues
(default: Premier League, LaLiga, Bundesliga, Serie A, Ligue 1), with at least 900
league minutes this season. Every chart states its pool, e.g.
"vs. top-5-league wingers, 900+ mins, 2026/27 (n=143)". 900 minutes is ten full
matches: below that, a couple of good or bad games distort per-90 numbers.

**How the pool is built** (`jobs/build_pool.py`, weekly): FotMob publishes a
league-wide minutes list, so one request per league finds everyone over the
threshold. Then each player's page is read with the same parser the report
uses, so the player and the pool are always measured the same way. That's roughly
1,000 page requests at 2.5 s each, about 45 minutes. A run can be capped with
`--max-requests`; the next run resumes, skipping players refreshed in the last
6 days. Reports only ever read the stored pool.

**Small groups are widened.** If a position group has fewer than 30 pool players,
the most similar role is added and the chart label says so. In December 2026 only
10 top-5-league players were listed as central attacking midfielders with 900+
minutes, so AMs are compared with "attacking midfielders & wingers" (n=67).
Fallbacks: AM↔W, CM↔DM, ST→AM/W (`scout/positions.py`).

First full build (3 Dec 2026, top 5 leagues, 900+ mins): 459 players. By group:
GK 77, CB 117, FB 69, DM 55, CM 36, AM 10, W 57, ST 38.

**Team-dependent stats** (a keeper's saves and goals conceded mostly reflect the
defence in front of him) are charted for context but never called a personal
strength or weakness. Goals prevented is the keeper's own number.

**Per 90.** Counting stats (tackles, shots, xG...) are divided by minutes and
multiplied by 90, so a regular starter and a rotation player compare fairly.
Rates (pass accuracy, save %, dribble success, duel win rate) are used as-is. A
stat FotMob doesn't show for a player's position (no aerials on a winger's page)
is left blank, not treated as zero.

**Percentile.** The share of the pool the player beats, with ties counted as half.
For "lower is better" stats (dispossessed, fouls, dribbled past, goals conceded) the
scale is flipped, so a high percentile always means good. A metric with fewer than
20 pool values gets no percentile. **Strengths** are ≥80th percentile, **weaknesses**
≤30th. This is decided in Python, and the LLM is only asked to explain it.

**Which metrics per position** (`scout/metrics.py`; comments there explain each):

| Group | What it measures, and why |
|---|---|
| GK | goals prevented (goals conceded vs. the quality of shots faced: the best single shot-stopping number), save %, saves, high claims, sweeper actions, passing |
| CB | aerial and ground duels, interceptions, tackles, clearances, dribbled past, then passing volume, accuracy and line-breaking passes |
| FB | 1v1 defending + recoveries, plus attacking output: xA, chances created, crosses, dribbles, touches in the box |
| DM | ball-winning (recoveries, interceptions, tackles, duels) and safe, progressive passing; dispossessed and fouls as risks |
| CM | a bit of everything: passing, creation (xA), goal threat (npxG), dribbling, defensive work |
| AM | creation (xA, chances, big chances), goal threat, dribbling, pressing in the final third |
| W | npxG, shots, xA, chances, dribbles and success rate, box touches, crosses, pressing |
| ST | npxG (penalties removed, since they inflate strikers' numbers), goals, shots, npxG per shot (shot quality), xGOT (finishing), box touches, aerials, link-up |

**Charts** (`scout/charts/`): a percentile pizza (one slice per metric, coloured by
category) and per-category bar panels. Both are labelled with percentile and value,
and carry the pool definition in the footer. The colours come from a palette checked
for colour-blind safety.

## The report (stage 3)

Flow: request -> parse (fast model, or a plain-text fallback) -> resolve -> FotMob
profile + stats -> percentiles -> Transfermarkt injuries -> analysis (strong model)
-> Streamlit tabs, with HTML and PDF export. Each section fails on its own: a
Transfermarkt outage leaves the injury tab with a warning, a missing pool leaves the
charts out, and so on.

**What the LLM is and isn't allowed to do.** Strengths (80th percentile or higher)
and weaknesses (30th or lower) are picked in Python; the model only explains them.
It receives one JSON payload (prompts live in `scout/llm/prompts.py`) with every
value rounded and every percentile already turned into a band word:

| Band | Percentile |
|---|---|
| elite | 90+ |
| very good | 75-89 |
| above average | 60-74 |
| average | 40-59 |
| below average | 25-39 |
| poor | 11-24 |
| very poor | 0-10 |

Models are loose with "top quartile"/"bottom decile" type phrases, so those are
banned. After the model answers, `scout/llm/guard.py` checks that every number in
the text appears in the payload and that no banned phrase is used; if either fails,
the model gets one corrective retry. Anything still wrong is shown to the reader as
a caution under the summary rather than hidden. Strength/weakness text for metrics
the model wasn't given is dropped. Rate limits are retried with backoff.

**Injury risk** (a simple, transparent rule, not a medical model): days missed over
the current and previous two seasons, under 40 = low, under 120 = moderate, else
high. One level is added when the same soft-tissue area (hamstring, groin, calf/Achilles,
thigh) has been injured three or more times in that window, because recurring muscle
injuries are the strongest simple predictor of the next one. Source: Transfermarkt,
which is crowd-maintained and misses minor knocks.

**Exports:** HTML (self-contained, images embedded) and PDF (xhtml2pdf, one bar
chart per category so nothing is cut at the page edge).

## The daily newsletter (stage 4)

Every morning one player aged 21 or under gets a short issue (about 250-400 words): who he
is, what makes him special, his two or three standout numbers with percentiles, and one chart.

**How the player is picked** (`scout/newsletter/picker.py`):
- Candidates come from FotMob's minute lists for the newsletter leagues (default: the
  pool leagues) with at least 450 league minutes. Why not the pool's 900? By December only
  about 30 under-21s in the top five leagues have 900 minutes, which would last a month.
  450 minutes is about five full games; the email says when the sample is small.
- Age is checked on the issue date. Birth dates are cached for a year, so after the first
  run most older players are skipped without a request.
- He must never have been featured (`newsletter_issues.fotmob_id` is unique), and he must have
  at least two position-relevant metrics at the 75th percentile or better. "What makes him
  special" needs something to point at. Team-dependent metrics don't count.
- The order is a shuffle seeded by the date, so a preview and the send pick the same player.

**Writing.** Python picks the standouts and every number. The model writes the prose under
the same guard as the full report (numbers must come from the data, no invented ranking
words), plus a word-count check, with one corrective retry. Without a Groq key a plain
template text is used, so the issue still goes out.

**Storage and sending.** The first time an issue is generated (by the job or by someone
opening the preview) it's stored as a draft. That claims the player, and the email sent at
07:00 is exactly what the preview showed. Each subscriber gets their own email with their own
unsubscribe link and a `List-Unsubscribe` header. The chart travels as an inline (CID)
image, because Gmail and Outlook block embedded `data:` images. An issue that reached anyone
is marked `sent`, so re-running the job never emails people twice.

**Which email provider?**
- **Gmail SMTP** (default) is the simplest for a personal project. Turn on 2-step
  verification, create an app password, and set `SMTP_USER`, `SMTP_PASSWORD` and `EMAIL_FROM`
  (your Gmail address). The limit is about 500 recipients a day.
- **Resend** needs a domain you own, verified in Resend's dashboard. The free plan allows 100
  emails a day and 3,000 a month.

**Streamlit pages.** *Newsletter* has the signup form and a "preview today's issue" toggle.
*Unsubscribe* (`/unsubscribe?token=...`) is hidden from the menu. It asks for one click to
confirm, so that mail-scanner bots that open links don't unsubscribe people.
There's no double opt-in. That's fine for a personal list, but anyone can type in someone
else's address.

## Deployment

The order matters: Supabase first, then the pool, then the app (its URL goes into the unsubscribe
links), then the newsletter.

### 1. Supabase
Covered in "Supabase setup" above: run `supabase/migrations/001_init.sql` in the SQL editor, and
copy the project URL and the **secret** key (`sb_secret_...`).

### 2. GitHub Actions
Repository → Settings → Secrets and variables → Actions.

**Secrets:**

| Secret | Used by |
|---|---|
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | pool + newsletter |
| `GROQ_API_KEY` | newsletter text (falls back to a template without it) |
| `EMAIL_FROM` | newsletter |
| `SMTP_USER`, `SMTP_PASSWORD` | if sending through Gmail |
| `RESEND_API_KEY` | if sending through Resend |

**Variables** (Variables tab; not secret):

| Variable | Default | |
|---|---|---|
| `APP_BASE_URL` | none | the Streamlit URL from step 3. Scheduled sends refuse to run until it's set |
| `EMAIL_PROVIDER` | `smtp` | or `resend` |
| `NEWSLETTER_MAX_AGE`, `NEWSLETTER_MIN_MINUTES` | 21, 450 | |

**Workflows** (`.github/workflows/`):

| Workflow | When | What |
|---|---|---|
| `tests` | every push / PR | offline pytest, no secrets needed |
| `build comparison pool` | Mondays 03:00 UTC, or Run workflow | refreshes the pool in Supabase (~45 min; players refreshed in the last 6 days are skipped, so a re-run resumes) |
| `daily newsletter` | 07:00 UTC daily, or Run workflow | scheduled runs send. Manual runs offer `dry-run` (download the rendered email from the run's artifacts), `test` (one address) or `send` |

First run: start *build comparison pool* by hand, then *daily newsletter* with mode `dry-run`,
then `test` to your own address. GitHub emails the repository owner when a scheduled run fails.

Free-tier notes: private repositories get 2,000 Actions minutes a month. This setup uses about
300 (4 pool builds × ~60 min + 30 newsletters × ~2 min). Public repositories don't count
minutes, but GitHub pauses their scheduled workflows after 60 days with no commits.

### 3. Streamlit Community Cloud
1. On share.streamlit.io, choose **Create app**, pick this repository, branch `main`, main file
   `streamlit_app.py`. Under *Advanced settings*, choose Python 3.11.
2. Paste your secrets in the TOML box. The template is in `.streamlit/secrets.toml.example`:
   `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `GROQ_API_KEY`, `APP_BASE_URL`. The app doesn't
   send email, so it needs no email keys.
3. Deploy, copy the app URL, and put it in `APP_BASE_URL`: the GitHub variable *and* the app's secrets.

Free apps sleep after a few days without visitors. Someone following an unsubscribe link then
sees Streamlit's "wake up" button first, and the page works after that.

**Untested from the cloud:** FotMob and Transfermarkt were tested from a home connection.
Some sites block data-centre IP addresses (GitHub Actions, Streamlit Cloud). If the pool build
fails with HTTP 403s, or the app's injury tab says Transfermarkt is unavailable, that is the
cause. The report still builds without the injury section. If it happens, the options are a
self-hosted GitHub runner on your own machine for the jobs, or running the pool build locally
(`python -m jobs.build_pool`), which writes to the same Supabase tables.

## Tests

`pytest` runs entirely offline against saved responses in `tests/fixtures`
(network access is blocked inside tests). Refresh fixtures with
`python -m scripts.save_fixtures`.

## Project layout

```
scout/
  config.py            settings (.env / st.secrets)
  positions.py         FotMob position code -> 8 groups
  metrics.py           metric catalogue + per-position sets
  resolver.py          cross-source player matching
  store.py             id-mapping store (Supabase / SQLite)
  db.py                pool storage (Supabase / SQLite)
  cache.py             Supabase-backed cache for parsed results
  pool.py              build + load the comparison pool
  analytics/           per90.py, percentiles.py, classify.py, injuries.py
  charts/              pizza.py, bars.py, profile.py (newsletter), interactive.py (Plotly), style.py
  llm/                 client.py (Groq), prompts.py, guard.py
  report.py            request parsing + report assembly
  newsletter/          picker.py, content.py, render.py, sender.py, issue.py, store.py
  export.py            HTML / PDF
  templates/           report.html, newsletter.html, newsletter.txt
app/                   report_page.py, newsletter_page.py, unsubscribe_page.py (Streamlit)
streamlit_app.py       Streamlit entry point
  sources/
    http.py            cached session, per-host throttle, retries
    fotmob.py          search, profile + stats parser, league stat lists
    transfermarkt.py   search, injury history
    goal_api.py        thin client with daily-quota guard
    whoscored.py       fallback stub
jobs/                  build_pool.py (weekly), send_newsletter.py (daily)
supabase/migrations/   001_init.sql
.github/workflows/     tests.yml, build_pool.yml, newsletter.yml
.streamlit/            config.toml, secrets.toml.example
scripts/               resolve_cli.py, save_fixtures.py, chart_demo.py, report_cli.py
tests/                 offline tests + fixtures
```
