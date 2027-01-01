"""Keeps every bank document in our database: officers read them, and every rule we use names one."""

import asyncio
import logging
from datetime import date
from pathlib import Path

import asyncpg

from app.engine.city import NO_RUN, City
from app.llm.client import LLM, LLMError
from app.llm.costs import CaseRef
from app.llm.pdfs import pdf_text

logger = logging.getLogger(__name__)

SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
TRY_AGAIN_AFTER = 60  # seconds


async def load_library(db: asyncpg.Pool, city: City, llm: LLM) -> None:
    """Save the library once, and keep trying while the city can't be reached."""
    while True:
        try:
            return await save_missing_documents(db, city, llm)
        except Exception as error:  # Our rules work without it, so the service goes on
            logger.warning("Can't load the bank documents yet: %r", error)
            await asyncio.sleep(TRY_AGAIN_AFTER)


async def save_missing_documents(db: asyncpg.Pool, city: City, llm: LLM) -> None:
    """The library is the same in every run, so most starts have nothing to save."""
    saved = {row["document_id"] for row in await db.fetch("select document_id from documents where run_key is null")}
    for document in await city.documents():
        if document["id"] in saved:
            continue
        try:
            await save_document(db, city, llm, document)
        except LLMError:
            logger.warning("No model could read %s, which is a scan. The next start tries again", document["id"])


async def save_document(
    db: asyncpg.Pool, city: City, llm: LLM, document: dict, run_id: str = NO_RUN, run_key: int | None = None
) -> str:
    """Save a document and return its text. Some come as text, some as a PDF, and some of those are scans."""
    text = document["body"]
    if text is None:
        text = await pdf_text(llm, await city.download(run_id, document["attachment"]["url"]), CaseRef(run_key))
    await db.execute(
        """insert into documents (run_key, document_id, issuer, title, issued, effective, replaces, body)
           values ($1, $2, $3, $4, $5, $6, $7, $8) on conflict do nothing""",
        run_key,
        document["id"],
        document["issuer"],
        document["title"],
        date.fromisoformat(document["issued"]),
        date.fromisoformat(document["effective"]),
        document["replaces"],
        text,
    )
    return text
