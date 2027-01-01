"""The money map: where the stolen money of a case went, and what was frozen on the way.

The victim's bank sees the whole way, and a bank that only froze money sees what touched its own accounts.
Only the bank that holds an account sees its id.
"""

from dataclasses import dataclass
from datetime import datetime

import asyncpg

from app.engine.ledger import CASH
from app.portal.money_map import Movement


@dataclass(frozen=True)
class Stop:
    bank: str  # Or CASH
    account_id: str | None
    verdict: str | None  # CRIMINAL, UNSURE, HONEST or None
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


async def draw(db: asyncpg.Pool, bank: str, case_key: int, home: str, movements: list[Movement]) -> Trail:
    """`movements` holds only what this bank may see. Another bank's freezes show only to the victim's bank."""
    freezes = await db.fetch(
        """select account_id,
                  coalesce(sum(amount) filter (where not for_now), 0)::bigint as frozen,
                  coalesce(sum(amount) filter (where for_now), 0)::bigint as for_now
           from (select account_id, amount, kind = 'TEMPORARY' or status = 'UNDER_REVIEW' as for_now
                 from freezes where case_key = $1 and status in ('ACTIVE', 'UNDER_REVIEW') and $2 in (bank, $3)) held
           group by account_id""",
        case_key,
        bank,
        home,
    )
    held = {row["account_id"]: row for row in freezes}
    bank_of = {move.to_account: move.to_bank for move in movements}
    verdicts = {move.to_account: move.verdict for move in movements}
    accounts = list(dict.fromkeys(name for move in movements for name in (move.from_account, move.to_account)))
    position = {account: index for index, account in enumerate(accounts)}

    def stop(account: str) -> Stop:
        # Only the victim's own account never received stolen money
        at_bank = CASH if account == CASH else bank_of.get(account, home)
        return Stop(
            bank=at_bank,
            account_id=account if at_bank == bank else None,
            verdict=verdicts.get(account),
            received=sum(move.amount for move in movements if move.to_account == account),
            frozen=held[account]["frozen"] if account in held else 0,
            for_now=held[account]["for_now"] if account in held else 0,
        )

    return Trail(
        stops=[stop(account) for account in accounts],
        flows=[
            Flow(position[move.from_account], position[move.to_account], move.amount, move.at) for move in movements
        ],
    )
