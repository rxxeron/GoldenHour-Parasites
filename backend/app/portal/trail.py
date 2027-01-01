"""The money map: where the stolen money of a case went, and what was frozen on the way.

Every bank in the case sees each stop's bank and amounts. Only the bank that holds an account sees its id.
"""

from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class Stop:
    bank: str  # Or CASH
    account_id: str | None
    received: int
    frozen: int
    for_now: int


@dataclass(frozen=True)
class Flow:
    """`source` and `target` are positions in `stops`."""

    source: int
    target: int
    amount: int
    at: datetime


@dataclass(frozen=True)
class Trail:
    stops: list[Stop]
    flows: list[Flow]


async def follow(db: asyncpg.Pool, bank: str, case_key: int) -> Trail:
    movements = await db.fetch("select * from movements where case_key = $1 order by at, ref", case_key)
    freezes = await db.fetch(
        """select account_id,
                  coalesce(sum(amount) filter (where not for_now), 0)::bigint as frozen,
                  coalesce(sum(amount) filter (where for_now), 0)::bigint as for_now
           from (select account_id, amount, kind = 'TEMPORARY' or status = 'UNDER_REVIEW' as for_now
                 from freezes where case_key = $1 and status in ('ACTIVE', 'UNDER_REVIEW')) held
           group by account_id""",
        case_key,
    )
    home = await db.fetchval("select bank from cases where case_key = $1", case_key)
    held = {row["account_id"]: row for row in freezes}
    bank_of = {row["to_account"]: row["to_bank"] for row in movements}
    accounts = list(dict.fromkeys(name for row in movements for name in (row["from_account"], row["to_account"])))
    position = {account: index for index, account in enumerate(accounts)}

    def stop(account: str) -> Stop:
        at_bank = bank_of.get(account, home)  # Only the victim's own account never received stolen money
        return Stop(
            bank=at_bank,
            account_id=account if at_bank == bank else None,
            received=sum(row["amount"] for row in movements if row["to_account"] == account),
            frozen=held[account]["frozen"] if account in held else 0,
            for_now=held[account]["for_now"] if account in held else 0,
        )

    return Trail(
        stops=[stop(account) for account in accounts],
        flows=[
            Flow(position[row["from_account"]], position[row["to_account"]], row["amount"], row["at"])
            for row in movements
        ],
    )
