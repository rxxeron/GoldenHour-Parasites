"""Each bank's access to the portal. Our service handles a bank's cases whatever its status here."""

from dataclasses import dataclass

import asyncpg


@dataclass(frozen=True)
class Bank:
    bank: str
    name: str
    status: str  # NO_OFFICER, WAITING, APPROVED or SUSPENDED


async def bank_names(db: asyncpg.Pool) -> dict[str, str]:
    rows = await db.fetch("select bank, name from portal_banks order by name")
    return {row["bank"]: row["name"] for row in rows}


async def list_banks(db: asyncpg.Pool) -> list[Bank]:
    """A bank is approved once one of its officers is."""
    rows = await db.fetch(
        """select bank, name,
                  case when suspended_at is not null then 'SUSPENDED'
                       when bool_or(approved_at is not null) then 'APPROVED'
                       when count(user_key) > 0 then 'WAITING'
                       else 'NO_OFFICER' end as status
           from portal_banks left join portal_users using (bank)
           group by bank, name, suspended_at order by name"""
    )
    return [Bank(**row) for row in rows]


async def set_suspended(db: asyncpg.Pool, bank: str, suspended: bool) -> bool:
    """Returns False when there is no such bank."""
    updated = await db.fetchval(
        """update portal_banks set suspended_at = case when $2 then coalesce(suspended_at, now()) end
           where bank = $1 returning true""",
        bank,
        suspended,
    )
    return bool(updated)
