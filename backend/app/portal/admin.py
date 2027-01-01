"""Admin-only overview across all banks: activity, failures and LLM costs."""

import json
from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class BankActivity:
    bank: str
    name: str
    open_cases: int
    closed_cases: int
    urgent_cases: int
    active_freezes: int
    active_frozen_amount: int
    corrections: int


@dataclass(frozen=True)
class ActivityStep:
    step_key: int
    run_key: int
    run_id: str
    case_key: int | None
    case_id: str | None
    bank: str | None
    at: datetime
    recorded_at: datetime
    kind: str
    summary: str
    result: str | None
    reason: str | None
    documents: list[str]
    evidence: list[str]
    unsure: str | None


@dataclass(frozen=True)
class ActivityAiCall:
    call_key: int
    run_key: int | None
    run_id: str | None
    case_key: int | None
    case_id: str | None
    bank: str | None
    at: datetime
    task: str
    model: str
    took_ms: int
    cost_usd: float
    error: str | None


@dataclass(frozen=True)
class AdminCaseFile:
    id: str
    name: str
    content_type: str


@dataclass(frozen=True)
class AdminCaseFreeze:
    freeze_id: str
    bank: str
    account_id: str
    amount: int
    kind: str
    status: str
    basis: str


@dataclass(frozen=True)
class AdminCaseBrief:
    case_key: int
    run_key: int
    run_id: str
    case_id: str
    bank: str
    kind: str
    outcome: str | None
    stolen_amount: int | None
    frozen_amount: int
    customer_name: str | None
    customer_wrote: str | None
    message_to_caller: str | None
    report_to_bank: str | None
    files: list[AdminCaseFile]
    freezes: list[AdminCaseFreeze]


@dataclass(frozen=True)
class AdminActivity:
    banks: list[BankActivity]
    recent_steps: list[ActivityStep]
    recent_ai_calls: list[ActivityAiCall]
    recent_cases: list[AdminCaseBrief]


@dataclass(frozen=True)
class FailedEvent:
    run_key: int
    run_id: str
    n: int
    kind: str
    at: datetime
    attempts: int
    handled: bool
    error: str


@dataclass(frozen=True)
class FailedLlmCall:
    call_key: int
    run_key: int | None
    run_id: str | None
    case_id: str | None
    bank: str | None
    task: str
    model: str
    error: str
    cost_usd: float
    took_ms: int
    called_at: datetime


@dataclass(frozen=True)
class AdminFailures:
    events: list[FailedEvent]
    llm_errors: list[FailedLlmCall]


@dataclass(frozen=True)
class ModelCost:
    model: str
    calls: int
    failed_calls: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass(frozen=True)
class CaseCost:
    case_key: int
    run_key: int
    run_id: str
    case_id: str
    bank: str
    kind: str
    outcome: str | None
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass(frozen=True)
class AdminCosts:
    total_cost_usd: float
    total_calls: int
    total_input_tokens: int
    total_cached_tokens: int
    total_output_tokens: int
    unassigned_cost_usd: float
    unassigned_calls: int
    by_model: list[ModelCost]
    by_case: list[CaseCost]


async def get_activity(db: asyncpg.Pool, *, run_key: int | None = None) -> AdminActivity:
    bank_rows = await db.fetch(
        """with case_counts as (
               select bank,
                      count(*) filter (where closed_at is null)::int as open_cases,
                      count(*) filter (where closed_at is not null)::int as closed_cases,
                      count(*) filter (where urgent and closed_at is null)::int as urgent_cases
               from cases
               group by bank
           ),
           freeze_counts as (
               select bank,
                      count(*) filter (where status in ('ACTIVE', 'UNDER_REVIEW'))::int as active_freezes,
                      coalesce(sum(amount) filter (where status in ('ACTIVE', 'UNDER_REVIEW')), 0)::bigint
                          as active_frozen_amount
               from freezes
               group by bank
           ),
           correction_counts as (
               select bank, count(*)::int as corrections
               from officer_corrections
               group by bank
           )
           select b.bank, b.name,
                  coalesce(c.open_cases, 0) as open_cases,
                  coalesce(c.closed_cases, 0) as closed_cases,
                  coalesce(c.urgent_cases, 0) as urgent_cases,
                  coalesce(f.active_freezes, 0) as active_freezes,
                  coalesce(f.active_frozen_amount, 0) as active_frozen_amount,
                  coalesce(oc.corrections, 0) as corrections
           from portal_banks b
           left join case_counts c using (bank)
           left join freeze_counts f using (bank)
           left join correction_counts oc using (bank)
           order by b.name"""
    )
    step_limit = 500 if run_key is not None else 200
    step_rows = await db.fetch(
        """select s.step_key, s.run_key, r.run_id, s.case_key, c.case_id, c.bank, s.at, s.recorded_at,
                  s.kind, s.summary, s.result, s.reason, s.documents, s.evidence, s.unsure
           from steps s
           join runs r on r.run_key = s.run_key
           left join cases c on c.case_key = s.case_key
           where ($1::bigint is null or s.run_key = $1)
           order by s.recorded_at desc, s.step_key desc
           limit $2""",
        run_key,
        step_limit,
    )
    ai_rows = await db.fetch(
        """select l.call_key, l.run_key, r.run_id, l.case_key, c.case_id, c.bank, l.called_at as at,
                  l.task, l.model, l.took_ms, l.cost_usd::double precision as cost_usd, l.error
           from llm_calls l
           left join runs r on r.run_key = l.run_key
           left join cases c on c.case_key = l.case_key
           where ($1::bigint is null or l.run_key = $1)
           order by l.called_at desc, l.call_key desc
           limit $2""",
        run_key,
        step_limit,
    )
    case_rows = await db.fetch(
        """select c.case_key, c.run_key, r.run_id, c.case_id, c.bank, c.kind, c.outcome, c.stolen_amount,
                  c.message_to_caller, c.report_to_bank,
                  coalesce(cm.frozen, 0)::bigint as frozen_amount,
                  (select customer_name from messages m
                   where m.case_key = c.case_key and m.customer_id = c.customer_id
                   order by m.at limit 1) as customer_name,
                  (select body from messages m
                   where m.case_key = c.case_key and m.customer_id = c.customer_id
                   order by m.at limit 1) as customer_wrote
           from cases c
           join runs r on r.run_key = c.run_key
           left join case_money cm on cm.case_key = c.case_key
           where ($1::bigint is null or c.run_key = $1)
           order by c.case_key desc
           limit 60""",
        run_key,
    )
    case_keys = [row["case_key"] for row in case_rows]
    files_by_case: dict[int, list[AdminCaseFile]] = {}
    freezes_by_case: dict[int, list[AdminCaseFreeze]] = {}
    if case_keys:
        file_rows = await db.fetch(
            """select case_key, files from messages
               where case_key = any($1::bigint[]) and files <> '[]'::jsonb
               order by at, message_id""",
            case_keys,
        )
        for frow in file_rows:
            raw = frow["files"]
            items = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(items, list):
                continue
            bucket = files_by_case.setdefault(frow["case_key"], [])
            seen = {f.id for f in bucket}
            for item in items:
                if not isinstance(item, dict):
                    continue
                fid = str(item.get("id") or item.get("name") or "file")
                if fid in seen:
                    continue
                seen.add(fid)
                bucket.append(
                    AdminCaseFile(
                        id=fid,
                        name=str(item.get("name") or fid),
                        content_type=str(item.get("content_type") or ""),
                    )
                )
        freeze_rows = await db.fetch(
            """select case_key, freeze_id, bank, account_id, amount, kind, status, basis
               from freezes
               where case_key = any($1::bigint[])
               order by since, freeze_id""",
            case_keys,
        )
        for fz in freeze_rows:
            freezes_by_case.setdefault(fz["case_key"], []).append(
                AdminCaseFreeze(
                    freeze_id=fz["freeze_id"],
                    bank=fz["bank"],
                    account_id=fz["account_id"],
                    amount=fz["amount"],
                    kind=fz["kind"],
                    status=fz["status"],
                    basis=fz["basis"],
                )
            )
    return AdminActivity(
        banks=[BankActivity(**row) for row in bank_rows],
        recent_steps=[ActivityStep(**row) for row in step_rows],
        recent_ai_calls=[ActivityAiCall(**row) for row in ai_rows],
        recent_cases=[
            AdminCaseBrief(
                **row,
                files=files_by_case.get(row["case_key"], []),
                freezes=freezes_by_case.get(row["case_key"], []),
            )
            for row in case_rows
        ],
    )


async def get_failures(db: asyncpg.Pool) -> AdminFailures:
    event_rows = await db.fetch(
        """select e.run_key, r.run_id, e.n, e.kind, e.at, e.attempts, (e.handled_at is not null) as handled, e.error
           from events e
           join runs r on r.run_key = e.run_key
           where e.error is not null
           order by e.received_at desc, e.n desc
           limit 100"""
    )
    llm_rows = await db.fetch(
        """select l.call_key, l.run_key, r.run_id, c.case_id, c.bank, l.task, l.model, l.error,
                  l.cost_usd::double precision as cost_usd, l.took_ms, l.called_at
           from llm_calls l
           left join runs r on r.run_key = l.run_key
           left join cases c on c.case_key = l.case_key
           where l.error is not null
           order by l.called_at desc, l.call_key desc
           limit 100"""
    )
    return AdminFailures(
        events=[FailedEvent(**row) for row in event_rows],
        llm_errors=[FailedLlmCall(**row) for row in llm_rows],
    )


async def get_costs(db: asyncpg.Pool) -> AdminCosts:
    totals = await db.fetchrow(
        """select coalesce(sum(cost_usd), 0)::double precision as total_cost_usd,
                  count(*)::int as total_calls,
                  coalesce(sum(input_tokens), 0)::bigint as total_input_tokens,
                  coalesce(sum(cached_tokens), 0)::bigint as total_cached_tokens,
                  coalesce(sum(output_tokens), 0)::bigint as total_output_tokens,
                  coalesce(sum(cost_usd) filter (where case_key is null), 0)::double precision
                      as unassigned_cost_usd,
                  count(*) filter (where case_key is null)::int as unassigned_calls
           from llm_calls"""
    )
    assert totals is not None
    model_rows = await db.fetch(
        """select model,
                  count(*)::int as calls,
                  count(*) filter (where error is not null)::int as failed_calls,
                  coalesce(sum(input_tokens), 0)::bigint as input_tokens,
                  coalesce(sum(cached_tokens), 0)::bigint as cached_tokens,
                  coalesce(sum(output_tokens), 0)::bigint as output_tokens,
                  coalesce(sum(cost_usd), 0)::double precision as cost_usd
           from llm_calls
           group by model
           order by cost_usd desc, calls desc, model"""
    )
    case_rows = await db.fetch(
        """select c.case_key, c.run_key, r.run_id, c.case_id, c.bank, c.kind, c.outcome,
                  count(l.call_key)::int as calls,
                  coalesce(sum(l.input_tokens), 0)::bigint as input_tokens,
                  coalesce(sum(l.output_tokens), 0)::bigint as output_tokens,
                  coalesce(sum(l.cost_usd), 0)::double precision as cost_usd
           from llm_calls l
           join cases c on c.case_key = l.case_key
           join runs r on r.run_key = c.run_key
           group by c.case_key, r.run_id
           order by cost_usd desc, c.case_key desc"""
    )
    return AdminCosts(
        **totals,
        by_model=[ModelCost(**row) for row in model_rows],
        by_case=[CaseCost(**row) for row in case_rows],
    )
