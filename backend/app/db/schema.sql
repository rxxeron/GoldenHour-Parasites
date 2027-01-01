-- Shared tables. Ask Nika before changing one.
-- This file runs at every start, so each statement must be safe to repeat.
-- A column ending in _id holds the city's id, such as R-1 or K-1. One ending in _key holds our own.

-- One play of a problem. The city's run_id repeats: a new Test Runner starts again from R-1.
create table if not exists runs (
    run_key            bigint generated always as identity primary key,
    city_url           text not null,
    run_id             text not null,
    status             text not null default 'JOINING',    -- JOINING, RUNNING or ENDED
    starts_at          timestamptz,
    ends_at            timestamptz,
    seconds_per_minute int,
    created_at         timestamptz not null default now()
);
create index if not exists runs_by_city_id on runs (city_url, run_id, run_key desc);

-- Every event the city sent, saved before we answer 200. handled_at is empty while work is left.
create table if not exists events (
    run_key     bigint not null references runs,
    n           int not null,
    kind        text not null,
    at          timestamptz not null,                      -- city time
    payload     jsonb not null,
    received_at timestamptz not null default now(),
    handled_at  timestamptz,
    attempts    int not null default 0,
    retry_at    timestamptz not null default now(),
    error       text,                                      -- the last failure, for the admin panel
    primary key (run_key, n)
);
create index if not exists events_waiting on events (run_key, n) where handled_at is null;
create index if not exists events_by_kind on events (run_key, kind, n);

-- A case we opened in the city.
create table if not exists cases (
    case_key          bigint generated always as identity primary key,
    run_key           bigint not null references runs,
    case_id           text not null,
    bank              text not null,                       -- where the customer logged in
    customer_id       text not null,
    kind              text not null,                       -- THEFT or RELEASE
    urgent            boolean not null default false,
    unsure            text,                                -- what we could not establish
    stolen_refs       text[] not null default '{}',        -- the transfers that took the money
    stolen_amount     bigint,
    outcome           text,
    message_to_caller text,
    report_to_bank    text,
    opened_at         timestamptz not null,
    closed_at         timestamptz,
    unique (run_key, case_id)
);

-- What we did and why, in order. case_key is empty for a message that needed no case.
create table if not exists steps (
    step_key    bigint generated always as identity primary key,
    run_key     bigint not null references runs,
    case_key    bigint references cases,
    message_id  text,
    at          timestamptz not null,                      -- city time
    recorded_at timestamptz not null default now(),
    kind        text not null,                             -- such as LOOKUP, ASK, DECISION, FREEZE or REPLY
    summary     text not null,
    result      text,
    reason      text,
    documents   text[] not null default '{}',
    evidence    text[] not null default '{}',
    unsure      text
);
-- For a checked account: its type and signs, to find similar accounts later, and the officer's correction that counted.
alter table steps add column if not exists pattern text[] not null default '{}';
alter table steps add column if not exists correction_key bigint;
create index if not exists steps_by_case on steps (case_key, step_key);
create index if not exists steps_by_run on steps (run_key, step_key);

-- The same step is written once, even when a case starts again after a restart.
create unique index if not exists steps_once on steps (case_key, kind, md5(summary || coalesce(result, '')));
create unique index if not exists steps_once_no_case
    on steps (run_key, coalesce(message_id, ''), kind, md5(summary || coalesce(result, '')))
    where case_key is null;

-- Every customer message, what we understood, and the case it belongs to (empty when it needed none).
create table if not exists messages (
    run_key       bigint not null references runs,
    message_id    text not null,
    case_key      bigint references cases,
    at            timestamptz not null,
    bank          text not null,
    customer_id   text not null,
    customer_name text not null,
    accounts      text[] not null,
    body          text not null,
    transfer_ref  text,
    files         jsonb not null default '[]',
    understood    jsonb,
    primary key (run_key, message_id)
);
create index if not exists messages_by_case on messages (case_key, at, message_id);

-- Requests to people and banks. `name` is ours, so a case that starts again finds the request it already sent.
create table if not exists actions (
    case_key  bigint not null references cases,
    name      text not null,
    request   jsonb not null,
    action_id text,                                        -- empty while we don't know whether the bank got it
    ready_at  timestamptz,
    result    jsonb,
    primary key (case_key, name)
);

-- Where the stolen money of a case went. Cases that share a to_account are linked.
create table if not exists movements (
    case_key     bigint not null references cases,
    ref          text not null,
    at           timestamptz not null,
    amount       bigint not null,                          -- the stolen part of the transfer
    from_account text not null,
    to_account   text not null,                            -- an account, or CASH
    to_bank      text not null,
    primary key (case_key, ref)
);
create index if not exists movements_by_to_account on movements (to_account);

-- Rules that a bank changed during a run.
create table if not exists rule_changes (
    run_key   bigint not null references runs,
    withdrawn text not null,
    document  text not null,
    bank      text not null,
    rules     jsonb not null,
    changed_at timestamptz not null default now(),
    primary key (run_key, document)
);
alter table rule_changes add column if not exists changed_at timestamptz not null default now();

-- Freezes that our requests made.
create table if not exists freezes (
    run_key    bigint not null references runs,
    freeze_id  text not null,
    case_key   bigint not null references cases,
    bank       text not null,
    account_id text not null,
    amount     bigint not null,                            -- whole Taka
    kind       text not null,                              -- TEMPORARY or PERMANENT
    status     text not null,
    basis      text not null,                              -- the document that allows it
    since      timestamptz not null,                       -- city time
    renewed_at timestamptz not null,                       -- city time. Only a temporary freeze is renewed
    primary key (run_key, freeze_id)
);
create index if not exists freezes_by_case on freezes (case_key);
