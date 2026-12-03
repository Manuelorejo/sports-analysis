-- Football Scouting Report Generator: initial schema.
-- Run once in the Supabase SQL editor (or `supabase db push`).
-- All tables have RLS enabled with no policies: only the service-role key
-- (used server-side by the Streamlit app and GitHub Actions) can read/write.

-- ---------------------------------------------------------------- player ids
create table if not exists players (
    fotmob_id      bigint primary key,
    name           text not null,
    club           text,
    birth_date     date,
    position_group text check (position_group in ('GK','CB','FB','DM','CM','AM','W','ST')),
    tm_id          bigint,
    tm_slug        text,
    goal_id        text,
    whoscored_id   bigint,
    confirmed      boolean not null default false,   -- user picked it from an ambiguous list
    updated_at     timestamptz not null default now()
);

create table if not exists player_aliases (
    query      text primary key,                     -- normalised search text, e.g. "lamine yamal"
    fotmob_id  bigint not null references players(fotmob_id) on delete cascade,
    created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------- response cache
-- Parsed source data that must survive Streamlit Cloud restarts.
create table if not exists http_cache (
    key        text primary key,                     -- e.g. "fotmob:player:1467236"
    source     text not null,
    payload    jsonb not null,
    fetched_at timestamptz not null default now(),
    expires_at timestamptz not null
);
create index if not exists http_cache_expires_idx on http_cache (expires_at);

-- ---------------------------------------------------------------- comparison pool
create table if not exists pool_players (
    season         text   not null,                  -- "2026/2027"
    fotmob_id      bigint not null,
    name           text   not null,
    club           text,
    league_id      int    not null,                  -- FotMob league id
    league_name    text,
    position_code  int,
    position_group text   not null,
    birth_date     date,
    age            int,
    minutes        int    not null,
    metrics        jsonb  not null,                  -- {metric_key: value}, per-90 or rate
    fetched_at     timestamptz not null default now(),
    primary key (season, fotmob_id)
);
create index if not exists pool_players_group_idx on pool_players (season, position_group, minutes);
create index if not exists pool_players_age_idx on pool_players (season, age);

create table if not exists pool_runs (
    id          bigint generated always as identity primary key,
    season      text not null,
    started_at  timestamptz not null default now(),
    finished_at timestamptz,
    status      text not null default 'running' check (status in ('running','partial','complete','failed')),
    requests    int  not null default 0,
    players     int  not null default 0,
    notes       text
);

-- ---------------------------------------------------------------- newsletter (stage 4)
create table if not exists subscribers (
    id                bigint generated always as identity primary key,
    email             text not null unique,
    status            text not null default 'active' check (status in ('active','unsubscribed')),
    unsubscribe_token text not null unique default replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', ''),
    created_at        timestamptz not null default now(),
    unsubscribed_at   timestamptz
);

create table if not exists newsletter_issues (
    id          bigint generated always as identity primary key,
    issue_date  date   not null unique,
    fotmob_id   bigint not null unique,                -- a player is never featured twice
    player_name text   not null,
    subject     text   not null,
    html        text   not null,
    text_body   text,
    sent_count  int    not null default 0,
    status      text   not null default 'draft' check (status in ('draft','sent','failed')),
    created_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------- security
alter table players           enable row level security;
alter table player_aliases    enable row level security;
alter table http_cache        enable row level security;
alter table pool_players      enable row level security;
alter table pool_runs         enable row level security;
alter table subscribers       enable row level security;
alter table newsletter_issues enable row level security;
