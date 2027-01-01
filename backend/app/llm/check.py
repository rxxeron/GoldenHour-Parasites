"""Tries each model with real calls: a Bangla message, 20 messages at once, and a scanned PDF if you give one.

    uv run python -m app.llm.check scan.pdf

It needs a model's key in .env, and costs about a cent.
"""

import asyncio
import sys
from pathlib import Path
from time import monotonic

import asyncpg
from pydantic import BaseModel

from app.db.pool import open_pool
from app.llm.client import Llm, LlmUnavailable, Model, Purpose
from app.llm.pdfs import pdf_text
from app.settings import load_settings

TASK = "Give the amount that was taken in Taka, and the transaction id. '5 hajar' is 5000."
BANGLA = "আমার একাউন্ট থেকে ১২ হাজার টাকা চলে গেছে, আমি কিছু করিনি। লেনদেন নম্বর TX-1234567।"
BANGLISH = "amar account theke {} hajar taka chole gese, ami kichu kori nai. taratari dekhen"
PURPOSE = Purpose("check the model")


class Report(BaseModel):
    amount: int | None
    transaction_id: str | None


async def check(db: asyncpg.Pool, model: Model, scan: Path | None) -> None:
    llm = Llm(db, [model])

    async def read(text: str) -> tuple[Report | None, float]:
        started = monotonic()
        try:
            return await llm.read(Report, TASK, text, PURPOSE), monotonic() - started
        except LlmUnavailable:
            return None, monotonic() - started

    found, seconds = await read(BANGLA)
    right = found == Report(amount=12_000, transaction_id="TX-1234567")
    print(f"\n{model.name}\n  Bangla message: {'right' if right else f'WRONG, {found}'} in {seconds:.1f} s")

    amounts = range(1, 21)
    answers = await asyncio.gather(*(read(BANGLISH.format(amount)) for amount in amounts))
    right = sum(
        bool(found) and found.amount == 1_000 * amount for (found, _), amount in zip(answers, amounts, strict=True)
    )
    print(f"  20 at once: {right} right, the slowest in {max(seconds for _, seconds in answers):.1f} s")

    if scan:
        started = monotonic()
        text = await pdf_text(llm, scan.read_bytes(), PURPOSE)
        print(f"  {scan.name} in {monotonic() - started:.1f} s, compare it with the page:\n\n{text}")
    await llm.close()


async def main(scan: Path | None) -> None:
    settings = load_settings()
    db = await open_pool(settings.database_url)
    for model in settings.models:
        await check(db, model, scan)
    await db.close()


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else None))
