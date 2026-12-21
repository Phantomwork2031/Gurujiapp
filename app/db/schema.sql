-- AI Guruji database. Safe to run many times (everything is "if not exists").
-- Runs automatically when the app starts.

create table if not exists users (
    id            bigserial primary key,
    token_hash    text unique not null,          -- sha256 of the browser's secret token (no login needed)
    created_at    timestamptz not null default now(),
    last_seen     timestamptz not null default now(),
    -- birth details (copied from the conversation state, for the owner's view)
    name          text,
    dob           date,
    birth_time    time,
    time_unknown  boolean not null default false,
    place         text,
    is_minor      boolean not null default false,
    -- conversation
    state         jsonb not null default '{}'::jsonb,
    free_used     integer not null default 0,     -- free questions already answered
    member_until  timestamptz,                    -- membership valid until (Stage 4)
    paused        boolean not null default false, -- owner took over / crisis: bot stays quiet
    paused_reason text
);

create table if not exists messages (
    id          bigserial primary key,
    user_id     bigint not null references users(id) on delete cascade,
    role        text not null check (role in ('user', 'guruji', 'owner', 'system')),
    text        text not null,
    created_at  timestamptz not null default now(),
    status      text not null default 'ok',      -- ok | queued (AI was busy; answered later)
    flags       jsonb not null default '[]'::jsonb,
    provider    text,
    model       text,
    tokens      integer not null default 0,
    seconds     real not null default 0
);
create index if not exists messages_user_idx on messages (user_id, id);

create table if not exists alerts (
    id          bigserial primary key,
    user_id     bigint references users(id) on delete cascade,
    kind        text not null,                    -- crisis | guardrail | ...
    detail      text,
    created_at  timestamptz not null default now(),
    resolved    boolean not null default false
);
create index if not exists alerts_open_idx on alerts (resolved, id);

-- Nominatim's usage policy asks us to cache results instead of repeating lookups.
create table if not exists geocode_cache (
    query         text primary key,
    display_name  text not null,
    lat           double precision not null,
    lon           double precision not null,
    tz            text not null,
    created_at    timestamptz not null default now()
);

-- Stage 4: special messages (e.g. the payment card) carry a kind and extra data.
alter table messages add column if not exists kind text not null default 'text';
alter table messages add column if not exists data jsonb not null default '{}'::jsonb;

-- Stage 4: UPI payments, confirmed by the owner by hand.
create table if not exists payments (
    id           bigserial primary key,
    user_id      bigint not null references users(id) on delete cascade,
    amount_paise integer not null,              -- e.g. 29937 = ₹299.37 (unique paise identify the payer)
    days         integer not null default 30,
    status       text not null default 'pending', -- pending | claimed | approved | rejected
    utr          text,                            -- 12-digit UPI reference, if the person sent it
    created_at   timestamptz not null default now(),
    claimed_at   timestamptz,
    decided_at   timestamptz
);
create index if not exists payments_status_idx on payments (status, id);
create index if not exists payments_user_idx on payments (user_id, id);

-- Stage 5: settings the owner changes from the control panel (price, switches...).
create table if not exists settings (
    key         text primary key,
    value       jsonb not null,
    updated_at  timestamptz not null default now()
);

-- Stage 6: daily rashifal reels (made + posted by GitHub Actions, see reels/).
create table if not exists reels (
    id          bigserial primary key,
    day         date not null,
    rashi       smallint not null,              -- 0 = Mesh ... 11 = Meen
    name_hi     text not null,
    text        text not null,
    source      text,                           -- ai:<provider> or fallback
    colour      text,
    number      smallint,
    caption_fb  text,
    caption_ig  text,
    video_fb    text,                           -- public download link
    video_ig    text,
    post_at     timestamptz,
    status      text not null default 'ready',  -- ready | posted | partial | failed | skipped
    fb_id       text,
    ig_id       text,
    error       text,
    posted_at   timestamptz,
    created_at  timestamptz not null default now(),
    unique (day, rashi)
);
create index if not exists reels_due on reels (status, post_at);

-- Link counter: which link brought people (…/fb, …/ig), per day.
alter table users add column if not exists source text;
create table if not exists link_clicks (
    day     date not null,
    source  text not null,
    clicks  integer not null default 0,
    primary key (day, source)
);

-- Promo reels made by the owner in the Gemini app (Veo) and uploaded in the panel.
alter table reels add column if not exists prompt text;
create table if not exists reel_videos (
    reel_id     bigint primary key references reels(id) on delete cascade,
    data        bytea not null,
    size        integer not null,
    uploaded_at timestamptz not null default now()
);

-- Paid digital products: the personal yearly report (₹299). The buyer keeps a secret link;
-- only its fingerprint is stored. Paid by UPI, approved by the owner like memberships.
create table if not exists orders (
    id             bigserial primary key,
    token_hash     text unique not null,
    product        text not null default 'year2027',
    name           text not null,
    dob            date not null,
    birth_time     time,
    place          text not null,
    lat            double precision,
    lon            double precision,
    tz             text,
    amount_paise   integer not null,
    status         text not null default 'pending',   -- pending | claimed | approved | rejected
    utr            text,
    source         text,
    preview        jsonb not null default '{}'::jsonb,
    report         jsonb,
    report_status  text not null default 'none',      -- none | making | ready | failed
    created_at     timestamptz not null default now(),
    claimed_at     timestamptz,
    decided_at     timestamptz,
    report_at      timestamptz
);
create index if not exists orders_status_idx on orders (status, id);
