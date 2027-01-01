"""Each bank's access to the portal. Our service handles a bank's cases whatever its status here."""

import asyncio
import time
from dataclasses import dataclass
from weakref import WeakKeyDictionary

import asyncpg

BANK_NAMES_TTL = 300.0
_bank_names_cache: tuple[int, float, dict[str, str]] | None = None
_bank_names_locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = WeakKeyDictionary()


@dataclass(frozen=True)
class Bank:
    bank: str
    name: str
    status: str  # NO_OFFICER, WAITING, APPROVED or SUSPENDED


def clear_bank_names_cache() -> None:
    global _bank_names_cache
    _bank_names_cache = None


async def bank_names(db: asyncpg.Pool) -> dict[str, str]:
    global _bank_names_cache
    pool_id = id(db)
    if _bank_names_cache is not None and _bank_names_cache[0] == pool_id and time.monotonic() < _bank_names_cache[1]:
        return dict(_bank_names_cache[2])

    loop = asyncio.get_running_loop()
    lock = _bank_names_locks.setdefault(loop, asyncio.Lock())
    async with lock:
        if (
            _bank_names_cache is not None
            and _bank_names_cache[0] == pool_id
            and time.monotonic() < _bank_names_cache[1]
        ):
            return dict(_bank_names_cache[2])
        rows = await db.fetch("select bank, name from portal_banks order by name")
        names = {row["bank"]: row["name"] for row in rows}
        if names:
            _bank_names_cache = (pool_id, time.monotonic() + BANK_NAMES_TTL, names)
        return dict(names)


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
