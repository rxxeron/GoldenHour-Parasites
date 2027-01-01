"""Short messages that a bank writes itself, such as new opening hours.

They help to answer questions. They never allow a freeze: only the city's bank documents can.
Replacing or removing a notice keeps the old row with removed_at set, so past answers stay explainable.
"""

from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class Notice:
    notice_key: int
    title: str
    body: str
    written_at: datetime


async def current_notices(db: asyncpg.Pool, bank: str) -> list[Notice]:
    """The newest first. Call this again for every answer, because a bank can change its notices."""
    rows = await db.fetch(
        """select notice_key, title, body, written_at from notices
           where bank = $1 and removed_at is null order by notice_key desc""",
        bank,
    )
    return [Notice(**row) for row in rows]


async def add_notice(db: asyncpg.Pool, bank: str, user_key: int, title: str, body: str) -> Notice:
    row = await db.fetchrow(
        """insert into notices (bank, title, body, written_by)
           values ($1, $2, $3, $4)
           returning notice_key, title, body, written_at""",
        bank,
        title,
        body,
        user_key,
    )
    assert row is not None
    return Notice(**row)


async def replace_notice(
    db: asyncpg.Pool, bank: str, user_key: int, notice_key: int, title: str, body: str
) -> Notice | None:
    """Mark the old notice removed and insert its replacement in one transaction."""
    async with db.acquire() as conn, conn.transaction():
        removed = await conn.fetchval(
            """update notices set removed_at = now()
               where notice_key = $1 and bank = $2 and removed_at is null
               returning notice_key""",
            notice_key,
            bank,
        )
        if removed is None:
            return None
        row = await conn.fetchrow(
            """insert into notices (bank, title, body, written_by)
               values ($1, $2, $3, $4)
               returning notice_key, title, body, written_at""",
            bank,
            title,
            body,
            user_key,
        )
        assert row is not None
        return Notice(**row)


async def remove_notice(db: asyncpg.Pool, bank: str, notice_key: int) -> bool:
    removed = await db.fetchval(
        """update notices set removed_at = now()
           where notice_key = $1 and bank = $2 and removed_at is null
           returning notice_key""",
        notice_key,
        bank,
    )
    return removed is not None
