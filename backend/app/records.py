"""What we did and why. Officers read these steps in the portal, so write them in plain words."""

from collections.abc import Sequence
from datetime import datetime

import asyncpg


async def add_step(
    db: asyncpg.Pool,
    *,
    run_key: int,
    at: datetime,
    kind: str,
    summary: str,
    case_key: int | None = None,
    message_id: str | None = None,
    result: str | None = None,
    reason: str | None = None,
    documents: Sequence[str] = (),
    evidence: Sequence[str] = (),
    unsure: str | None = None,
    pattern: Sequence[str] = (),
    correction_key: int | None = None,
) -> None:
    await db.execute(
        """insert into steps (run_key, case_key, message_id, at, kind, summary, result, reason,
                              documents, evidence, unsure, pattern, correction_key)
           values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13) on conflict do nothing""",
        run_key,
        case_key,
        message_id,
        at,
        kind,
        summary,
        result,
        reason,
        list(documents),
        list(evidence),
        unsure,
        list(pattern),
        correction_key,
    )
