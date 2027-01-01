"""Cases, freezes and steps shown in a bank's portal.

An officer sees cases opened at their bank, and cross-bank cases where we froze an account at their bank.
For a cross-bank freeze, the receiving bank sees its own freezes and the investigation steps, but never
the home bank's customer id, caller reply or bank report.
"""

from dataclasses import dataclass
from datetime import datetime

import asyncpg

from app.portal.corrections import StepCorrection, corrections_for_case
from app.portal.money_map import LinkedCase, Movement, case_movements, linked_cases_for


@dataclass(frozen=True)
class CaseSummary:
    case_key: int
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
    corrections: list[StepCorrection]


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
    movements: list[Movement]
    linked_cases: list[LinkedCase]


async def list_cases(db: asyncpg.Pool, bank: str) -> list[CaseSummary]:
    """Open, urgent and unsure cases first, newest first within each group."""
    rows = await db.fetch(
        """select c.case_key, r.run_id, c.case_id, c.bank,
                  case when c.bank = $1 then 'HOME' else 'FREEZE_BANK' end as role,
                  c.kind, c.urgent, c.unsure, c.stolen_amount, c.outcome, c.opened_at, c.closed_at,
                  count(f.freeze_id)::int as freeze_count,
                  coalesce(sum(f.amount) filter (where f.status in ('ACTIVE', 'UNDER_REVIEW')), 0)::bigint
                      as active_freeze_amount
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
    return [CaseSummary(**row) for row in rows]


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
    movements = await case_movements(db, case_key, bank, row["bank"])
    linked = await linked_cases_for(db, case_key, bank)
    by_step = await corrections_for_case(db, case_key, bank)
    return CaseDetail(
        case_key=row["case_key"],
        run_id=row["run_id"],
        case_id=row["case_id"],
        bank=row["bank"],
        role="HOME" if is_home else "FREEZE_BANK",
        kind=row["kind"],
        urgent=row["urgent"],
        unsure=row["unsure"],
        stolen_amount=row["stolen_amount"],
        outcome=row["outcome"],
        opened_at=row["opened_at"],
        closed_at=row["closed_at"],
        customer_id=row["customer_id"] if is_home else None,
        message_to_caller=row["message_to_caller"] if is_home else None,
        report_to_bank=row["report_to_bank"] if is_home else None,
        freezes=[Freeze(**f) for f in freeze_rows],
        steps=[Step(**s, corrections=by_step.get(s["step_key"], [])) for s in step_rows],
        movements=movements,
        linked_cases=linked,
    )
