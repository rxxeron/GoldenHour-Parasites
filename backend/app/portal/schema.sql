-- The portal's tables. They refer to the shared tables in app/db/schema.sql, which must exist first.
-- This file runs at every start, so each statement must be safe to repeat.
-- Naseeh reads notices and Nika reads officer_corrections. Tell them before changing those two.

-- Suspending a bank closes only its portal. Its cases are still handled.
create table if not exists portal_banks (
    bank         text primary key,                         -- the city's id, such as BCB
    name         text not null,
    suspended_at timestamptz
);
insert into portal_banks (bank, name) values
    ('BCB', 'Byte City Bank'),
    ('DOEL', 'Doel Wallet'),
    ('NEON', 'Neon Bank'),
    ('OHB', 'Old Harbour Bank'),
    ('SKY', 'Skyline Bank')
on conflict do nothing;

-- People who sign in. An admin has no bank. An officer sees nothing until approved_at is set.
-- Each officer is approved, not only the bank: otherwise anyone could sign up for a bank that is already in.
create table if not exists portal_users (
    user_key      bigint generated always as identity primary key,
    email         text not null unique,                    -- always lower case
    password_hash text not null,
    role          text not null check (role in ('ADMIN', 'OFFICER')),
    bank          text references portal_banks,
    approved_at   timestamptz,
    signed_up_at  timestamptz not null default now(),
    check ((role = 'OFFICER') = (bank is not null))
);

-- Only a hash of the cookie is kept, so reading this table doesn't let anyone sign in.
create table if not exists portal_sessions (
    token_hash text primary key,
    user_key   bigint not null references portal_users on delete cascade,
    expires_at timestamptz not null
);

-- Short messages that a bank writes itself. They help to answer questions and never allow a freeze.
-- Replacing a notice removes it and adds another, so we can still show what an old answer was based on.
create table if not exists notices (
    notice_key bigint generated always as identity primary key,
    bank       text not null references portal_banks,
    title      text not null,
    body       text not null,
    written_by bigint not null references portal_users,
    written_at timestamptz not null default now(),
    removed_at timestamptz                                 -- empty while the notice is current
);
create index if not exists notices_current on notices (bank) where removed_at is null;

-- An officer says that a recorded decision was wrong, and why. The step leads to its case.
create table if not exists officer_corrections (
    correction_key bigint generated always as identity primary key,
    step_key       bigint not null references steps on delete cascade,
    bank           text not null references portal_banks,
    written_by     bigint not null references portal_users,
    why            text not null,
    written_at     timestamptz not null default now()
);
create index if not exists officer_corrections_by_step on officer_corrections (step_key);
