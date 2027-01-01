-- What each LLM call cost. This file runs at every start, so each statement must be safe to repeat.

create table if not exists llm_calls (
    call_key      bigint generated always as identity primary key,
    run_key       bigint references runs,                  -- empty for work outside a run
    case_key      bigint references cases,                 -- empty until the message has a case
    message_id    text,
    task          text not null,                           -- such as READ_MESSAGE
    model         text not null,
    input_tokens  int not null,                            -- cached ones included
    cached_tokens int not null,
    output_tokens int not null,                            -- thinking included
    cost_usd      numeric(12, 6) not null,
    took_ms       int not null,
    error         text,                                    -- why the answer was not used, as a short code
    called_at     timestamptz not null default now()
);
create index if not exists llm_calls_by_case on llm_calls (case_key);
create index if not exists llm_calls_by_message on llm_calls (run_key, message_id);
