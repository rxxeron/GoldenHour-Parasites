"""Reads our records for the team portal. The connection can't write."""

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
select c.case_key, r.run_id, c.case_id, c.bank, c.kind, c.urgent, c.outcome, c.unsure,
       count(l.call_key)::int as ai_calls, coalesce(sum(l.cost_usd), 0)::float as usd
from cases c join runs r using (run_key) left join llm_calls l using (case_key)
where r.created_at >= $1 group by c.case_key, r.run_id order by c.case_key desc limit 100"""

PROBLEMS = """
select * from (
    select received_at as at, 'City event ' || kind as what, error as why, handled_at is not null as recovered
    from events where error is not null and received_at >= $1
    union all
    select called_at, 'AI: ' || task || ' by ' || model, error, null from llm_calls
    where error is not null and called_at >= $1
) as found order by at desc limit 50"""

NEW_CALLS = """
select call_key as key, extract(epoch from called_at)::float as at, case_key, task, model, took_ms,
       cost_usd::float as usd, error from llm_calls where call_key > $1 order by call_key desc limit $2"""

NEW_STEPS = """
select step_key as key, extract(epoch from recorded_at)::float as at, case_key, kind, summary, result
from steps where step_key > $1 order by step_key desc limit $2"""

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
