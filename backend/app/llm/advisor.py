"""A second opinion on a theft report. It is advice: the bank's rule and the records still decide every freeze."""

import logging

import asyncpg
import httpx

from app.llm.client import Purpose

logger = logging.getLogger(__name__)

URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
MODEL = "gemini-decision-2"
USD_PER_MILLION_TOKENS = 0.10
TIME_LIMIT = 4.0  # seconds. The money doesn't wait for an opinion

QUESTION = {
    "type": "noul",
    "instructions": "Do the bank records support that the caller's money was taken without permission or by a trick?",
    "criteria": {
        "true_description": "The records agree with the caller, and show signs of theft.",
        "false_description": "The records contradict the caller, or it is a quarrel over goods, or an ordinary payment.",
    },
}


class Advisor:
    def __init__(self, db: asyncpg.Pool, api_key: str | None):
        self._db = db
        self._api_key = api_key
        self._http = httpx.AsyncClient(timeout=TIME_LIMIT)

    async def close(self) -> None:
        await self._http.aclose()

    async def likelihood_of_theft(self, material: str, purpose: Purpose) -> float | None:
        """Between 0 and 1, or None when there is no opinion in time."""
        if self._api_key is None:
            return None
        body = {"model": MODEL, "input": material, "questions": {"theft": QUESTION}}
        try:
            response = await self._http.post(URL, headers={"x-goog-api-key": self._api_key}, json=body)
            response.raise_for_status()
            answer = response.json()
            likelihood = float(answer["answers"]["theft"]["noul"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            logger.warning("No second opinion: %s", type(error).__name__)
            return None
        tokens = (answer.get("usage") or {}).get("total_tokens", 0)
        await self._db.execute(
            """insert into llm_calls (run_key, case_key, purpose, model, tokens_in, tokens_out, cost_usd)
               values ($1, $2, $3, $4, $5, 0, $6)""",
            purpose.run_key,
            purpose.case_key,
            purpose.name,
            MODEL,
            tokens,
            tokens * USD_PER_MILLION_TOKENS / 1_000_000,
        )
        return likelihood
