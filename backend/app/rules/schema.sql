-- The bank documents. This file runs at every start, so each statement must be safe to repeat.

create table if not exists documents (
    run_key     bigint references runs,                    -- empty for the library, set when it came during a run
    document_id text not null,
    issuer      text not null,
    title       text not null,
    issued      date not null,
    effective   date not null,                             -- in force from this day
    replaces    text,
    body        text not null,                             -- for a PDF, the text we read in it
    unique nulls not distinct (run_key, document_id)
);
