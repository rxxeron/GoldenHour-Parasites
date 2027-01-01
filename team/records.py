"""Reads our records for the team's page. The connection can't write."""

import asyncpg

AI_JOBS = """
select task, model, count(*)::int as calls, count(error)::int as failed,
       percentile_cont(0.5) within group (order by took_ms)::int as ms, sum(cost_usd)::float as usd
from llm_calls where called_at >= $1 group by task, model order by task, calls desc"""

COUNTS = """
select (select count(*)::int from events where received_at >= $1) as events,
       (select count(*)::int from events where received_at >= $1 and handled_at is not null) as events_handled,
       (select count(*)::int from steps where kind = 'FREEZE' and recorded_at >= $1) as freezes_asked,
       (select count(*)::int from steps where kind = 'FREEZE' and result = 'ACCEPTED' and recorded_at >= $1)
           as freezes_accepted,
       (select count(*)::int from cases c join runs r using (run_key) where r.created_at >= $1) as cases,
       (select count(closed_at)::int from cases c join runs r using (run_key) where r.created_at >= $1)
           as cases_closed"""

CASES = """
select c.case_key, r.run_id, c.case_id, c.bank, c.kind, c.urgent, c.outcome, c.unsure, c.stolen_amount as stolen,
       (select sum(amount)::bigint from freezes f
        where f.case_key = c.case_key and f.kind = 'PERMANENT' and f.status = 'ACTIVE') as frozen,
       count(l.call_key)::int as ai_calls, coalesce(sum(l.cost_usd), 0)::float as usd
from cases c join runs r using (run_key) left join llm_calls l using (case_key)
where r.created_at >= $1 group by c.case_key, r.run_id order by c.case_key desc limit 500"""

PROBLEMS = """
select * from (
    select received_at as at, 'City event ' || kind as what, error as why, handled_at is not null as recovered
    from events where error is not null and received_at >= $1
    union all
    select called_at, 'AI: ' || task || ' by ' || model, error, null from llm_calls
    where error is not null and called_at >= $1
) as found order by at desc limit 50"""

CALLS = """
select extract(epoch from called_at)::float as at, case_key, task, model, took_ms, cost_usd::float as usd, error
from llm_calls
where called_at >= $1 and called_at <= $2 and (error is not null or not $4)
  and position($3 in lower(concat_ws(' ', 'case', case_key, task, model, error))) > 0
order by called_at desc limit $5"""

STEPS = """
select extract(epoch from recorded_at)::float as at, case_key, kind, summary, result
from steps
where recorded_at >= $1 and recorded_at <= $2 and (result like 'REJECTED%' or not $4)
  and position($3 in lower(concat_ws(' ', 'case', case_key, kind, summary, result))) > 0
order by recorded_at desc limit $5"""

LOG_COUNTS = """
select (select count(*)::int from llm_calls where called_at >= $1) as calls,
       (select count(*)::int from steps where recorded_at >= $1) as steps"""

# An event that we gave up on has handled_at = retry_at, because both are set at that moment.
# One that the end of the run cut off says RUN_ENDED. The event RUN_ENDED itself always does.
RUNS = """
select r.run_key, r.run_id, r.city_url, r.status, extract(epoch from r.created_at)::float as began,
       e.*, m.*, c.*, s.*, f.*, l.*
from (select * from runs where $1::bigint is null or run_key = $1 order by run_key desc limit 30) r
cross join lateral (
    select count(*) filter (where kind <> 'RUN_ENDED')::int as events,
           count(*) filter (where kind <> 'RUN_ENDED' and handled_at is not null
               and (error is null or (error <> 'RUN_ENDED' and handled_at > retry_at)))::int as events_handled,
           extract(epoch from min(received_at))::float as first_event,
           extract(epoch from max(received_at))::float as last_event
    from events where run_key = r.run_key
) e
cross join lateral (
    select count(*)::int as messages,
           count(*) filter (where case_key is not null or exists (
               select 1 from steps where run_key = r.run_key and message_id = messages.message_id and kind = 'REPLY'
           ))::int as messages_answered
    from messages where run_key = r.run_key
) m
cross join lateral (
    select count(*)::int as cases, count(closed_at) filter (where outcome is not null)::int as cases_closed,
           count(*) filter (where closed_at is not null and message_to_caller <> '' and report_to_bank <> '')::int
               as cases_explained,
           count(closed_at)::int as cases_ended
    from cases where run_key = r.run_key
) c
cross join lateral (
    select count(*) filter (where kind = 'DECISION')::int as decisions,
           count(*) filter (where kind = 'DECISION' and reason <> '' and evidence <> '{}')::int as decisions_explained,
           count(*) filter (where kind = 'FREEZE')::int as freezes_asked,
           count(*) filter (where kind = 'FREEZE' and result = 'ACCEPTED')::int as freezes_accepted
    from steps where run_key = r.run_key
) s
cross join lateral (
    select count(*)::int as freezes,
           count(*) filter (where not (freezes.status = 'UNDER_REVIEW'
               or freezes.status = 'ACTIVE' and freezes.kind = 'TEMPORARY'))::int as freezes_settled
    from freezes join cases using (case_key) where freezes.run_key = r.run_key and closed_at is not null
) f
cross join lateral (
    select count(*)::int as ai_calls, coalesce(sum(cost_usd), 0)::float as usd from llm_calls where run_key = r.run_key
) l
order by r.run_key desc"""

RUN_CASES = """
select case_key, case_id, bank, kind, urgent, outcome, unsure, stolen_amount, message_to_caller, report_to_bank,
       opened_at, closed_at from cases where run_key = $1 order by case_key"""

RUN_STEPS = """
select case_key, message_id, at, kind, summary, result, reason, documents, evidence, unsure
from steps where run_key = $1 order by step_key"""

RUN_FREEZES = """
select case_key, freeze_id, bank, account_id, amount, kind, status, basis, since
from freezes where run_key = $1 order by freeze_id"""

RUN_MESSAGES = "select message_id, case_key, at, bank, body from messages where run_key = $1 order by at, message_id"

STORY = """
select * from (
    select extract(epoch from recorded_at)::float as at, 'step' as what, kind as name, summary, result, reason, unsure,
           documents, evidence, null::float as usd, null::int as ms
    from steps where case_key = $1
    union all
    select extract(epoch from called_at)::float, 'ai', task, model, error, null, null, '{}', '{}',
           cost_usd::float, took_ms
    from llm_calls where case_key = $1
) as story order by at"""


async def open_records(url: str) -> asyncpg.Pool:
    only_read = {"default_transaction_read_only": "on", "statement_timeout": "4000"}
    return await asyncpg.create_pool(url, min_size=0, max_size=3, server_settings=only_read)
