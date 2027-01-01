"""Cases, freezes and steps shown in a bank's portal.

An officer sees cases opened at their bank, and cross-bank cases where we froze an account at their bank.
For a cross-bank freeze, the receiving bank sees its own freezes and the investigation steps, but never
the home bank's customer, what they wrote, our replies or the bank report. Nobody sees another bank's account ids.
"""

from dataclasses import dataclass
from datetime import datetime

import asyncpg

from app.portal import corrections, trail
from app.portal.privacy import Privacy


@dataclass(frozen=True)
class Money:
    """Whole Taka. `loose` is neither frozen nor known to be cashed out."""

    stolen: int
    frozen: int
    for_now: int
    cash: int
    loose: int


@dataclass(frozen=True)
class CaseSummary:
    case_key: int
    run_key: int
    run_id: str
    case_id: str
    bank: str
    role: str  # HOME when opened at this bank, FREEZE_BANK when only a freeze is at this bank
    kind: str
    urgent: bool
    unsure: str | None
    stolen_amount: int | None
    outcome: str | None
    opened_at: datetime
    closed_at: datetime | None
    freeze_count: int
    active_freeze_amount: int
    customer_name: str | None  # Only for the customer's own bank
    money: Money | None  # Empty when there is no theft


@dataclass(frozen=True)
class Freeze:
    freeze_id: str
    case_key: int
    case_id: str
    run_id: str
    case_bank: str
    bank: str
    account_id: str
    amount: int
    kind: str
    status: str
    basis: str
    since: datetime
    renewed_at: datetime


@dataclass(frozen=True)
class Step:
    step_key: int
    at: datetime
    kind: str
    summary: str
    result: str | None
    reason: str | None
    documents: list[str]
    evidence: list[str]
    unsure: str | None
    corrections: list[corrections.Correction]


@dataclass(frozen=True)
class LinkedCase:
    case_key: int
    case_id: str
    bank: str
    stolen_amount: int | None


@dataclass(frozen=True)
class CaseDetail:
    case_key: int
    run_id: str
    case_id: str
    bank: str
    role: str
    kind: str
    urgent: bool
    unsure: str | None
    stolen_amount: int | None
    outcome: str | None
    opened_at: datetime
    closed_at: datetime | None
    customer_id: str | None
    message_to_caller: str | None
    report_to_bank: str | None
    freezes: list[Freeze]
    steps: list[Step]
    customer_name: str | None
    customer_wrote: str | None
    money: Money | None
    trail: trail.Trail
    linked: list[LinkedCase]
    linked_elsewhere: int  # Linked cases that don't involve this bank
    llm_cost_usd: float
    llm_calls: int


async def list_cases(db: asyncpg.Pool, bank: str) -> list[CaseSummary]:
    """Open, urgent and unsure cases first, newest first within each group."""
    rows = await db.fetch(
        """select c.case_key, c.run_key, r.run_id, c.case_id, c.bank,
                  case when c.bank = $1 then 'HOME' else 'FREEZE_BANK' end as role,
                  c.kind, c.urgent, c.unsure, c.stolen_amount, c.outcome, c.opened_at, c.closed_at,
                  count(f.freeze_id)::int as freeze_count,
                  coalesce(sum(f.amount) filter (where f.status in ('ACTIVE', 'UNDER_REVIEW')), 0)::bigint
                      as active_freeze_amount,
                  case when c.bank = $1 then (select customer_name from messages m
                      where m.case_key = c.case_key and m.customer_id = c.customer_id limit 1) end as customer_name
           from cases c
           join runs r on r.run_key = c.run_key
           left join freezes f on f.case_key = c.case_key and f.bank = $1
           where c.bank = $1 or f.freeze_id is not null
           group by c.case_key, r.run_id
           order by (c.closed_at is not null), c.urgent desc,
                    (c.unsure is not null and c.unsure <> '') desc,
                    c.opened_at desc, c.case_key desc""",
        bank,
    )
    money = {
        row["case_key"]: _money(row)
        for row in await db.fetch(
            "select * from case_money where case_key = any($1::bigint[])", [row["case_key"] for row in rows]
        )
    }
    privacy = await Privacy.of(db, bank)
    return [
        CaseSummary(**{**row, "unsure": privacy.hide_accounts(row["unsure"])}, money=money.get(row["case_key"]))
        for row in rows
    ]


def _money(row: asyncpg.Record) -> Money:
    return Money(row["stolen"], row["frozen"], row["for_now"], row["cash"], row["loose"])


async def list_freezes(db: asyncpg.Pool, bank: str) -> list[Freeze]:
    """Only freezes at this bank. Active and temporary freezes come first."""
    rows = await db.fetch(
        """select f.freeze_id, f.case_key, c.case_id, r.run_id, c.bank as case_bank,
                  f.bank, f.account_id, f.amount, f.kind, f.status, f.basis, f.since, f.renewed_at
           from freezes f
           join cases c on c.case_key = f.case_key
           join runs r on r.run_key = f.run_key
           where f.bank = $1
           order by (f.status not in ('ACTIVE', 'UNDER_REVIEW')),
                    (f.kind <> 'TEMPORARY'),
                    f.since desc, f.freeze_id""",
        bank,
    )
    return [Freeze(**row) for row in rows]


async def get_case(db: asyncpg.Pool, bank: str, case_key: int) -> CaseDetail | None:
    """None when the case doesn't exist or doesn't involve this bank."""
    row = await db.fetchrow(
        """select c.case_key, r.run_id, c.case_id, c.bank, c.kind, c.urgent, c.unsure,
                  c.stolen_amount, c.outcome, c.opened_at, c.closed_at,
                  c.customer_id, c.message_to_caller, c.report_to_bank
           from cases c
           join runs r on r.run_key = c.run_key
           where c.case_key = $1
             and (c.bank = $2 or exists (
                 select 1 from freezes f where f.case_key = c.case_key and f.bank = $2
             ))""",
        case_key,
        bank,
    )
    if row is None:
        return None

    freeze_rows = await db.fetch(
        """select f.freeze_id, f.case_key, c.case_id, r.run_id, c.bank as case_bank,
                  f.bank, f.account_id, f.amount, f.kind, f.status, f.basis, f.since, f.renewed_at
           from freezes f
           join cases c on c.case_key = f.case_key
           join runs r on r.run_key = f.run_key
           where f.case_key = $1 and f.bank = $2
           order by f.since, f.freeze_id""",
        case_key,
        bank,
    )
    step_rows = await db.fetch(
        """select step_key, at, kind, summary, result, reason, documents, evidence, unsure
           from steps
           where case_key = $1
           order by at, step_key""",
        case_key,
    )

    is_home = row["bank"] == bank
    privacy = await Privacy.of(db, bank)
    written = await corrections.for_case(db, bank, case_key)
    caller = await db.fetchrow(
        """select m.customer_name, m.body from messages m join cases c using (case_key)
           where m.case_key = $1 and m.customer_id = c.customer_id order by m.at limit 1""",
        case_key,
    )
    money = await db.fetchrow("select * from case_money where case_key = $1", case_key)
    cost = await db.fetchrow(
        "select coalesce(sum(cost_usd), 0)::float8 as usd, count(*) as calls from llm_calls where case_key = $1",
        case_key,
    )
    linked = await _linked_cases(db, bank, case_key)
    return CaseDetail(
        case_key=row["case_key"],
        run_id=row["run_id"],
        case_id=row["case_id"],
        bank=row["bank"],
        role="HOME" if is_home else "FREEZE_BANK",
        kind=row["kind"],
        urgent=row["urgent"],
        unsure=privacy.hide_accounts(row["unsure"]),
        stolen_amount=row["stolen_amount"],
        outcome=row["outcome"],
        opened_at=row["opened_at"],
        closed_at=row["closed_at"],
        customer_id=row["customer_id"] if is_home else None,
        message_to_caller=row["message_to_caller"] if is_home else None,
        report_to_bank=privacy.hide_accounts(row["report_to_bank"]) if is_home else None,
        freezes=[Freeze(**f) for f in freeze_rows],
        steps=[
            Step(**privacy.step(dict(step), is_home=is_home), corrections=written.get(step["step_key"], []))
            for step in step_rows
        ],
        customer_name=caller["customer_name"] if caller and is_home else None,
        customer_wrote=caller["body"] if caller and is_home else None,
        money=_money(money) if money else None,
        trail=await trail.follow(db, bank, case_key),
        linked=[LinkedCase(**dict(case)) for case, visible in linked if visible],
        linked_elsewhere=sum(not visible for _, visible in linked),
        llm_cost_usd=cost["usd"],
        llm_calls=cost["calls"],
    )


async def _linked_cases(db: asyncpg.Pool, bank: str, case_key: int) -> list[tuple[asyncpg.Record, bool]]:
    """Cases of the same run whose stolen money reached the same account, and whether this bank may open each.

    Cash is not an account, and an account that we judged honest links nobody.
    """
    rows = await db.fetch(
        """select other.case_key, other.case_id, other.bank, other.stolen_amount
           from cases this join cases other on other.run_key = this.run_key and other.case_key <> this.case_key
           where this.case_key = $1
             and exists (
                 select 1 from movements ours join movements theirs using (to_account)
                 where ours.case_key = this.case_key and theirs.case_key = other.case_key and to_account <> 'CASH'
                   and not exists (
                       select 1 from steps s where s.case_key in (this.case_key, other.case_key)
                         and s.kind = 'ASSESS' and s.result like 'HONEST%' and to_account = any(s.evidence)))
           order by other.opened_at""",
        case_key,
    )
    allowed = {
        row["case_key"]
        for row in await db.fetch(
            """select case_key from cases c where case_key = any($1::bigint[])
               and (bank = $2 or exists (select 1 from freezes f where f.case_key = c.case_key and f.bank = $2))""",
            [row["case_key"] for row in rows],
            bank,
        )
    }
    return [(row, row["case_key"] in allowed) for row in rows]
