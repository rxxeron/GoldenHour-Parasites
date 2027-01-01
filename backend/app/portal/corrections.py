"""An officer says that a recorded decision was wrong, and why."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class Correction:
    why: str
    written_at: datetime


async def for_case(db: asyncpg.Pool, bank: str, case_key: int) -> dict[int, list[Correction]]:
    """This bank's corrections by step, the oldest first."""
    rows = await db.fetch(
        """select step_key, why, written_at from officer_corrections join steps using (step_key)
           where case_key = $1 and bank = $2 order by correction_key""",
        case_key,
        bank,
    )
    by_step = defaultdict(list)
    for row in rows:
        by_step[row["step_key"]].append(Correction(row["why"], row["written_at"]))
    return by_step


async def add(db: asyncpg.Pool, bank: str, user_key: int, step_key: int, why: str) -> bool:
    """Returns False when the step doesn't exist or its case doesn't involve this bank."""
    added = await db.fetchval(
        """insert into officer_corrections (step_key, bank, written_by, why)
           select step_key, $2, $3, $4 from steps join cases c using (case_key)
           where step_key = $1
             and (c.bank = $2 or exists (select 1 from freezes f where f.case_key = c.case_key and f.bank = $2))
           returning true""",
        step_key,
        bank,
        user_key,
        why,
    )
    return bool(added)
