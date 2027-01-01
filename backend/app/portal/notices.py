"""Short messages that a bank writes itself, such as new opening hours.

They help to answer questions. They never allow a freeze: only the city's bank documents can.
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
