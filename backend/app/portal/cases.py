"""Cases, freezes and steps shown in a bank's portal.

An officer sees cases opened at their bank, and cross-bank cases where we froze an account at their bank.
For a cross-bank freeze, the receiving bank sees its own freezes and the investigation steps, but never
the home bank's customer, what they wrote, our replies or the bank report. Nobody sees another bank's account ids.
"""

import json
from dataclasses import dataclass
from datetime import datetime

import asyncpg

from app.portal import trail
from app.portal.corrections import StepCorrection, corrections_for_case
from app.portal.money_map import LinkedCase, case_movements, linked_cases_for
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
    money: Money | None  # Empty when there is no theft, or for another bank's customer


@dataclass(frozen=True)
class Freeze:
    freeze_id: str
    case_key: int
    case_id: str
    run_key: int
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
class Lesson:
    case_key: int
    case_id: str
    run_id: str
    why: str


@dataclass(frozen=True)
class CaseFile:
    id: str
    name: str
    content_type: str


@dataclass(frozen=True)
class AiCall:
    call_key: int
    at: datetime
    task: str
    model: str
    took_ms: int
    cost_usd: float
    error: str | None


@dataclass(frozen=True)
class Step:
    step_key: int
    at: datetime
    recorded_at: datetime
    kind: str
    summary: str
    result: str | None
    reason: str | None
    documents: list[str]
    evidence: list[str]
    unsure: str | None
    corrections: list[StepCorrection]
    can_teach: bool  # A correction of this step counts in later, similar cases
    learned_from: Lesson | None  # The correction by this bank that counted here


@dataclass(frozen=True)
class CaseDetail:
    case_key: int
    run_key: int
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
    ai_calls: list[AiCall]
    files: list[CaseFile]
    customer_name: str | None
    customer_wrote: str | None
    money: Money | None
    trail: trail.Trail
    linked_cases: list[LinkedCase]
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
            "select * from case_money where case_key = any($1::bigint[]) and bank = $2",
            [row["case_key"] for row in rows],
            bank,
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
        """select f.freeze_id, f.case_key, c.case_id, f.run_key, r.run_id, c.bank as case_bank,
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
        """select c.case_key, c.run_key, r.run_id, c.case_id, c.bank, c.kind, c.urgent, c.unsure,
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
        """select f.freeze_id, f.case_key, c.case_id, f.run_key, r.run_id, c.bank as case_bank,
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
        """select step_key, at, recorded_at, kind, summary, result, reason, documents, evidence, unsure, correction_key,
                  pattern <> '{}' as can_teach
           from steps
           where case_key = $1
           order by at, step_key""",
        case_key,
    )
    ai_rows = await db.fetch(
        """select call_key, called_at as at, task, model, took_ms, cost_usd::double precision as cost_usd, error
           from llm_calls
           where case_key = $1
           order by called_at, call_key""",
        case_key,
    )

    is_home = row["bank"] == bank
    privacy = await Privacy.of(db, bank)
    written = await corrections_for_case(db, case_key, bank)
    caller = await db.fetchrow(
        """select m.customer_name, m.body from messages m join cases c using (case_key)
           where m.case_key = $1 and m.customer_id = c.customer_id order by m.at limit 1""",
        case_key,
    )
    file_rows = await db.fetch(
        "select files from messages where case_key = $1 and files <> '[]'::jsonb order by at, message_id",
        case_key,
    )
    case_files = _parse_files(file_rows) if is_home else []
    money = await db.fetchrow("select * from case_money where case_key = $1", case_key)
    cost = await db.fetchrow(
        "select coalesce(sum(cost_usd), 0)::float8 as usd, count(*) as calls from llm_calls where case_key = $1",
        case_key,
    )
    movements = await case_movements(db, case_key, bank, row["bank"])
    lessons = await _lessons(db, bank, [step["correction_key"] for step in step_rows])
    linked = await linked_cases_for(db, case_key, bank)
    return CaseDetail(
        case_key=row["case_key"],
        run_key=row["run_key"],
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
            Step(
                **privacy.step(
                    {name: value for name, value in step.items() if name != "correction_key"}, is_home=is_home
                ),
                corrections=written.get(step["step_key"], []),
                learned_from=lessons.get(step["correction_key"]),
            )
            for step in step_rows
        ],
        ai_calls=[AiCall(**row) for row in ai_rows],
        files=case_files,
        customer_name=caller["customer_name"] if caller and is_home else None,
        customer_wrote=caller["body"] if caller and is_home else None,
        money=_money(money) if money and is_home else None,
        trail=await trail.draw(db, bank, case_key, row["bank"], movements),
        linked_cases=[privacy.linked_case(case) for case in linked],
        llm_cost_usd=cost["usd"],
        llm_calls=cost["calls"],
    )


def _parse_files(rows: list[asyncpg.Record]) -> list[CaseFile]:
    seen: set[str] = set()
    found: list[CaseFile] = []
    for row in rows:
        raw = row["files"]
        items = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            file_id = str(item.get("id") or "")
            name = str(item.get("name") or file_id or "Attachment")
            key = file_id or name
            if key in seen:
                continue
            seen.add(key)
            found.append(CaseFile(id=file_id or name, name=name, content_type=str(item.get("content_type") or "")))
    return found


async def _lessons(db: asyncpg.Pool, bank: str, correction_keys: list[int | None]) -> dict[int, Lesson]:
    """This bank's own corrections. What another bank's officer wrote stays there."""
    rows = await db.fetch(
        """select o.correction_key, o.why, c.case_key, c.case_id, r.run_id
           from officer_corrections o join steps s using (step_key) join cases c using (case_key)
           join runs r on r.run_key = c.run_key
           where o.correction_key = any($1::bigint[]) and o.bank = $2""",
        [key for key in correction_keys if key],
        bank,
    )
    return {row["correction_key"]: Lesson(row["case_key"], row["case_id"], row["run_id"], row["why"]) for row in rows}
