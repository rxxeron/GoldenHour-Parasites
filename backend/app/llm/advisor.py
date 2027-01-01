"""A second opinion on a theft report. It is advice: the bank's rule and the records still decide every freeze."""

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
        "false_description": "The records contradict the caller, or it is a quarrel over goods, or an ordinary payment.",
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
            response = await self._http.post(URL, headers={"x-goog-api-key": self._api_key}, json=body)
            response.raise_for_status()
            answer = response.json()
            likelihood = float(answer["answers"]["theft"]["noul"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            logger.warning("No second opinion: %s", type(error).__name__)
            return None
        tokens = Tokens(input=(answer.get("usage") or {}).get("total_tokens") or 0)
        took_ms = round((time.monotonic() - started) * 1000)
        await save_call(self._db, case, task="SECOND_OPINION", model=MODEL, tokens=tokens, took_ms=took_ms, error=None)
        return likelihood
