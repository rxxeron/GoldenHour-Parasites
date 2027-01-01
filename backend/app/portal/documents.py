"""Read-only bank and city-wide documents shown in a bank's portal."""

from dataclasses import dataclass
from datetime import date

import asyncpg


@dataclass(frozen=True)
class BankDocument:
    document_id: str
    issuer: str
    title: str
    issued: date
    effective: date
    replaces: str | None
    body: str
    run_key: int | None
    run_id: str | None


async def list_documents(db: asyncpg.Pool, bank: str) -> list[BankDocument]:
    """This bank's documents plus city-wide documents, never another bank's."""
    rows = await db.fetch(
        """select d.document_id, d.issuer, d.title, d.issued, d.effective, d.replaces, d.body, d.run_key, r.run_id
           from documents d
           left join runs r on r.run_key = d.run_key
           where d.issuer = $1 or d.issuer not in (select bank from portal_banks)
           order by (d.issuer <> $1), (d.run_key is null), d.effective desc, d.document_id""",
        bank,
    )
    return [BankDocument(**row) for row in rows]


async def list_all_documents(db: asyncpg.Pool) -> list[BankDocument]:
    """Every bank and city document, for the admin panel."""
    rows = await db.fetch(
        """select d.document_id, d.issuer, d.title, d.issued, d.effective, d.replaces, d.body, d.run_key, r.run_id
           from documents d
           left join runs r on r.run_key = d.run_key
           order by (d.run_key is null), d.issuer, d.effective desc, d.document_id"""
    )
    return [BankDocument(**row) for row in rows]
