"""Tries the key with real calls to both models: a Bangla message, 20 messages at once and a scanned PDF.

    uv run python -m app.llm.check scan.pdf

It costs a few cents and needs GEMINI_API_KEY and DATABASE_URL in .env.
"""

import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

from app.db.pool import open_pool
from app.llm.client import BACKUP_MODEL, MAIN_MODEL, LLMError, open_llm
from app.llm.costs import CaseRef
from app.llm.messages import read_message
from app.llm.pdfs import read_pdf

BANGLA = "আমার একাউন্ট থেকে ১২ হাজার টাকা চলে গেছে, আমি কিছু করিনি। লেনদেন নম্বর TX-1234567।"
BANGLISH = "amar account theke {amount} hajar taka chole gese, ami kichu kori nai. taratari dekhen"
NO_CASE = CaseRef()


async def main(scan: Path | None) -> None:
    load_dotenv()
    db = await open_pool(os.environ["DATABASE_URL"])
    for model in (MAIN_MODEL, BACKUP_MODEL):
        print(f"\n=== {model}")
        started = datetime.now(UTC)
        llm = await open_llm(db, os.environ["GEMINI_API_KEY"], main_model=model, backup_model=model)
        try:
            print((await read_message(llm, BANGLA, NO_CASE)).model_dump_json(indent=2))
            texts = [BANGLISH.format(amount=amount) for amount in range(1, 21)]
            answers = await asyncio.gather(
                *(read_message(llm, text, NO_CASE) for text in texts), return_exceptions=True
            )
            print(f"20 at once: {sum(not isinstance(answer, Exception) for answer in answers)} answered")
            if scan:
                print((await read_pdf(llm, scan.read_bytes(), NO_CASE)).model_dump_json(indent=2))
        except LLMError as error:
            print(f"Failed: {error}")
        await llm.close()
        totals = await db.fetchrow(
            """select count(*) as calls, count(error) as failed, round(avg(took_ms)) as average_ms,
                      max(took_ms) as slowest_ms, sum(cost_usd) as cost_usd
               from llm_calls where model = $1 and called_at >= $2""",
            model,
            started,
        )
        print(dict(totals))
    await db.close()


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else None))
