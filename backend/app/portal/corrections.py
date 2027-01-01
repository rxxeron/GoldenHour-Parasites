"""Officer corrections recorded against case steps.

An officer can flag a recorded step as wrong and explain why. Each bank sees only its own
officers' corrections so internal notes and officer emails never cross banks.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import asyncpg

ShouldBe = Literal["HONEST", "CRIMINAL"]


@dataclass(frozen=True)
class StepCorrection:
    correction_key: int
    step_key: int
    written_by: str
    why: str
    should_be: ShouldBe | None
    written_at: datetime


@dataclass(frozen=True)
class UsedCase:
    case_key: int
    case_id: str
    run_id: str


@dataclass(frozen=True)
class CorrectionSummary:
    correction_key: int
    case_key: int
    case_id: str
    run_id: str
    step_key: int
    step_kind: str
    step_summary: str
    written_by: str
    why: str
    written_at: datetime
    used_in: list[int]  # Cases where it counted, and that this bank may open
    used_in_cases: list[UsedCase]


async def corrections_for_case(db: asyncpg.Pool, case_key: int, bank: str) -> dict[int, list[StepCorrection]]:
    """Corrections written by this bank for steps of this case, grouped by step_key."""
    rows = await db.fetch(
        """select oc.correction_key, oc.step_key, u.email as written_by, oc.why, oc.should_be, oc.written_at
           from officer_corrections oc
           join steps s on s.step_key = oc.step_key
           join portal_users u on u.user_key = oc.written_by
           where s.case_key = $1 and oc.bank = $2
           order by oc.written_at, oc.correction_key""",
        case_key,
        bank,
    )
    by_step: dict[int, list[StepCorrection]] = {}
    for row in rows:
        item = StepCorrection(**row)
        by_step.setdefault(item.step_key, []).append(item)
    return by_step


async def add_correction(
    db: asyncpg.Pool,
    *,
    bank: str,
    user_key: int,
    case_key: int,
    step_key: int,
    why: str,
    should_be: ShouldBe | None,
) -> StepCorrection | None:
    """None when the step doesn't belong to a case visible to this bank.

    Raises ValueError if `should_be` is attached to a non-ASSESS step or one without a pattern.
    """
    step = await db.fetchrow(
        """select s.kind, s.pattern
           from steps s
           join cases c on c.case_key = s.case_key
           where s.case_key = $1 and s.step_key = $2
             and (c.bank = $3 or exists (
                 select 1 from freezes f where f.case_key = c.case_key and f.bank = $3
             ))""",
        case_key,
        step_key,
        bank,
    )
    if step is None:
        return None
    if should_be is not None and (step["kind"] != "ASSESS" or not step["pattern"]):
        raise ValueError("A verdict correction can only be added to an account assessment step.")
    row = await db.fetchrow(
        """insert into officer_corrections (step_key, bank, written_by, why, should_be)
           values ($1, $2, $3, $4, $5)
           returning correction_key, step_key,
                     (select email from portal_users where user_key = $3) as written_by,
                     why, should_be, written_at""",
        step_key,
        bank,
        user_key,
        why,
        should_be,
    )
    assert row is not None
    return StepCorrection(**row)


async def list_corrections(db: asyncpg.Pool, bank: str) -> list[CorrectionSummary]:
    """All corrections recorded by this bank, newest first."""
    rows = await db.fetch(
        """select oc.correction_key, c.case_key, c.case_id, r.run_id,
                  s.step_key, s.kind as step_kind, s.summary as step_summary,
                  u.email as written_by, oc.why, oc.written_at,
                  array(select distinct used.case_key from steps used join cases uc using (case_key)
                        where used.correction_key = oc.correction_key
                          and (uc.bank = $1 or exists (
                              select 1 from freezes f where f.case_key = uc.case_key and f.bank = $1
                          )) order by used.case_key) as used_in
           from officer_corrections oc
           join steps s on s.step_key = oc.step_key
           join cases c on c.case_key = s.case_key
           join runs r on r.run_key = c.run_key
           join portal_users u on u.user_key = oc.written_by
           where oc.bank = $1
           order by oc.written_at desc, oc.correction_key desc""",
        bank,
    )
    used_keys = sorted({ck for row in rows for ck in row["used_in"]})
    used_map: dict[int, UsedCase] = {}
    if used_keys:
        used_rows = await db.fetch(
            """select c.case_key, c.case_id, r.run_id
               from cases c join runs r on r.run_key = c.run_key
               where c.case_key = any($1::bigint[])""",
            used_keys,
        )
        used_map = {urow["case_key"]: UsedCase(**urow) for urow in used_rows}
    return [
        CorrectionSummary(**row, used_in_cases=[used_map[ck] for ck in row["used_in"] if ck in used_map])
        for row in rows
    ]
