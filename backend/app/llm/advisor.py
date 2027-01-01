"""A second opinion on a theft report. It is advice: the bank's rule and the records still decide every freeze."""

import asyncio
import logging
import time

import asyncpg
import httpx

from app.llm.costs import CaseRef, Tokens, save_call

logger = logging.getLogger(__name__)

URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
MODEL = "gemini-decision-2"
TIME_LIMIT = 4.0  # seconds. The money doesn't wait for an opinion

QUESTION = {
    "type": "noul",
    "instructions": "Do the bank records support that the money was taken without permission or by a trick?",
    "criteria": {
        "true_description": "The records agree with the caller, and show signs of theft.",
        "false_description": "The records contradict the caller, or show a quarrel over goods or an ordinary payment.",
    },
}


class Advisor:
    def __init__(self, db: asyncpg.Pool, api_key: str):
        self._db = db
        self._api_key = api_key
        self._http = httpx.AsyncClient(timeout=TIME_LIMIT)

    async def close(self) -> None:
        await self._http.aclose()

    async def likelihood_of_theft(self, material: str, case: CaseRef) -> float | None:
        """Between 0 and 1, or None when there is no opinion in time."""
        started = time.monotonic()
        body = {"model": MODEL, "input": material, "questions": {"theft": QUESTION}}
        try:
            async with asyncio.timeout(TIME_LIMIT):
                response = await self._http.post(URL, headers={"x-goog-api-key": self._api_key}, json=body)
                response.raise_for_status()
                answer = response.json()
                likelihood = float(answer["answers"]["theft"]["noul"])
        except (TimeoutError, httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            name = "TIMED_OUT" if isinstance(error, TimeoutError) else type(error).__name__
            logger.warning("No second opinion: %s", name)
            await self._save(case, Tokens(), round((time.monotonic() - started) * 1000), name)
            return None
        tokens = Tokens(input=(answer.get("usage") or {}).get("total_tokens") or 0)
        took_ms = round((time.monotonic() - started) * 1000)
        await self._save(case, tokens, took_ms, None)
        return likelihood

    async def _save(self, case: CaseRef, tokens: Tokens, took_ms: int, error: str | None) -> None:
        try:
            await save_call(
                self._db, case, task="SECOND_OPINION", model=MODEL, tokens=tokens, took_ms=took_ms, error=error
            )
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError):
            logger.exception("Can't save the cost of SECOND_OPINION")
