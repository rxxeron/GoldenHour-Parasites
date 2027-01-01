"""What the admin sees across all banks: the money in each run, what failed, and what the LLM cost."""

from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class BankActivity:
    run_key: int
    run_id: str
    bank: str
    name: str
    cases: int
    open_cases: int
    stolen: int
    frozen: int
    for_now: int
    cash: int
    loose: int


@dataclass(frozen=True)
class Failure:
    run_key: int | None
    run_id: str | None
    at: datetime
    kind: str  # EVENT, REFUSED or LLM
    what: str
    detail: str
    solved: bool


@dataclass(frozen=True)
class TaskCost:
    task: str
    calls: int
    usd: float


@dataclass(frozen=True)
class CaseCost:
    case_key: int
    run_id: str
    case_id: str
    bank: str
    calls: int
    usd: float


@dataclass(frozen=True)
class Costs:
    total_usd: float
    case_count: int
    tasks: list[TaskCost]
    cases: list[CaseCost]


async def by_bank(db: asyncpg.Pool) -> list[BankActivity]:
    """One row for each bank in each run, the newest run first. A case counts for the bank that opened it."""
    rows = await db.fetch(
        """select r.run_key, r.run_id, b.bank, b.name, count(c.case_key)::int as cases,
                  (count(c.case_key) filter (where c.closed_at is null))::int as open_cases,
                  coalesce(sum(m.stolen), 0)::bigint as stolen, coalesce(sum(m.frozen), 0)::bigint as frozen,
                  coalesce(sum(m.for_now), 0)::bigint as for_now, coalesce(sum(m.cash), 0)::bigint as cash,
                  coalesce(sum(m.loose), 0)::bigint as loose
           from runs r cross join portal_banks b
           left join cases c on c.run_key = r.run_key and c.bank = b.bank
           left join case_money m on m.case_key = c.case_key
           group by r.run_key, b.bank order by r.run_key desc, sum(m.stolen) desc nulls last, b.name"""
    )
    return [BankActivity(**row) for row in rows]


async def failures(db: asyncpg.Pool) -> list[Failure]:
    """The latest hundred, unsolved ones first. A refusal is solved once the same case got a freeze accepted later."""
    rows = await db.fetch(
        """select * from (
               select e.run_key, e.received_at as at, 'EVENT' as kind, e.kind || ' event ' || e.n as what,
                      e.error as detail, e.handled_at is not null as solved
               from events e where e.error is not null
               union all
               select s.run_key, s.recorded_at, 'REFUSED', s.summary, s.result,
                      exists (select 1 from steps later where later.case_key = s.case_key
                              and later.step_key > s.step_key and later.kind = s.kind and later.result like 'ACCEPTED%')
               from steps s where s.result like 'REJECTED%' and s.kind <> 'CLOSE'
               union all
               select l.run_key, l.called_at, 'LLM', l.task || ' with ' || l.model, l.error,
                      exists (select 1 from llm_calls later where later.call_key > l.call_key and later.task = l.task
                              and later.message_id is not distinct from l.message_id
                              and later.case_key is not distinct from l.case_key and later.error is null)
               from llm_calls l where l.error is not null
           ) failed left join (select run_key, run_id from runs) r using (run_key)
           order by solved, at desc limit 100"""
    )
    return [Failure(**row) for row in rows]


async def costs(db: asyncpg.Pool) -> Costs:
    tasks = await db.fetch(
        "select task, count(*) as calls, sum(cost_usd)::float8 as usd from llm_calls group by task order by usd desc"
    )
    cases = await db.fetch(
        """select c.case_key, r.run_id, c.case_id, c.bank, count(l.call_key) as calls,
                  coalesce(sum(l.cost_usd), 0)::float8 as usd
           from cases c join runs r using (run_key) left join llm_calls l on l.case_key = c.case_key
           group by c.case_key, r.run_id order by usd desc, c.case_key desc"""
    )
    return Costs(
        total_usd=sum(task["usd"] for task in tasks),
        case_count=len(cases),
        tasks=[TaskCost(**row) for row in tasks],
        cases=[CaseCost(**row) for row in cases],
    )
