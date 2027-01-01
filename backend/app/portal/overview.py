"""For the admin: where the stolen money of each run stands, and which of our requests a bank refused."""

from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class BankMoney:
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
class Refusal:
    run_key: int
    run_id: str
    at: datetime
    summary: str
    result: str
    solved: bool


async def money_by_bank(db: asyncpg.Pool) -> list[BankMoney]:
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
    return [BankMoney(**row) for row in rows]


async def refusals(db: asyncpg.Pool) -> list[Refusal]:
    """The latest fifty. One is solved once the same case got the same kind of request accepted later."""
    rows = await db.fetch(
        """select s.run_key, r.run_id, s.recorded_at as at, s.summary, s.result,
                  exists (select 1 from steps later where later.case_key = s.case_key and later.step_key > s.step_key
                          and later.kind = s.kind and later.result like 'ACCEPTED%') as solved
           from steps s join runs r using (run_key)
           where s.result like 'REJECTED%' and s.kind <> 'CLOSE'
           order by s.recorded_at desc limit 50"""
    )
    return [Refusal(**row) for row in rows]
