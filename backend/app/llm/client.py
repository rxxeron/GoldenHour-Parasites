"""The only place that calls an LLM. It sets the time limit, tries a backup model and saves every cost."""

import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import asyncpg
import httpx
from pydantic import BaseModel, ValidationError

from app.llm.costs import PRICES, CaseRef, Tokens, save_call

logger = logging.getLogger(__name__)

URL = "https://generativelanguage.googleapis.com/v1/interactions"
SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")

MAIN_MODEL = "gemini-helium"
BACKUP_MODEL = "gemini-3.5-flash-lite"
MAX_OUTPUT_TOKENS = 16_000  # Stops a runaway answer. Thinking counts too
PAUSE = 2.0  # seconds before the last try

Thinking = Literal["minimal", "low", "medium", "high"]


class LLMError(Exception):
    """No model gave a usable answer. It names only models and error codes, never what a caller wrote."""


@dataclass(frozen=True)
class Reply[Answer: BaseModel]:
    """What came back from one call. We pay for its tokens even when there is no usable answer."""

    answer: Answer | None = None
    tokens: Tokens = Tokens()
    error: str | None = None


class LLM:
    def __init__(
        self,
        db: asyncpg.Pool,
        key: str,
        main_model: str = MAIN_MODEL,
        backup_model: str = BACKUP_MODEL,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        for model in (main_model, backup_model):
            if model not in PRICES:
                raise ValueError(f"Add the price of {model} to app/llm/costs.py first")
        self._db = db
        self._order = (main_model, backup_model, main_model)
        # No limit here: `ask` sets one for the whole call
        self._http = httpx.AsyncClient(headers={"x-goog-api-key": key}, timeout=None, transport=transport)

    async def close(self) -> None:
        await self._http.aclose()

    async def ask[Answer: BaseModel](
        self,
        task: str,
        case: CaseRef,
        shape: type[Answer],
        instructions: str,
        content: str | list[dict],
        *,
        thinking: Thinking = "low",
        seconds: float = 15,
    ) -> Answer:
        """Ask the main model, then the backup, then the main one again. `seconds` is the limit for each."""
        request = {
            "system_instruction": instructions,
            "input": content,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": shape.model_json_schema(),
            },
            "generation_config": {"thinking_level": thinking, "max_output_tokens": MAX_OUTPUT_TOKENS},
            "store": False,  # Google must not keep what callers write
        }
        errors: list[str] = []
        for model in self._order:
            if len(errors) == 2:
                await asyncio.sleep(PAUSE)
            started = time.monotonic()
            reply = await self._call(model, request, shape, seconds)
            took_ms = round((time.monotonic() - started) * 1000)
            await self._save(case, task=task, model=model, reply=reply, took_ms=took_ms)
            if reply.answer is not None:
                return reply.answer
            logger.warning("%s: no answer from %s (%s)", task, model, reply.error)
            errors.append(f"{model} {reply.error}")
        raise LLMError(f"{task}: {', '.join(errors)}")

    async def _call[Answer: BaseModel](
        self, model: str, request: dict, shape: type[Answer], seconds: float
    ) -> Reply[Answer]:
        try:
            async with asyncio.timeout(seconds):
                response = await self._http.post(URL, json={"model": model, **request})
            if not response.is_success:
                return Reply(error=_error_code(response))
            body = response.json()
        except TimeoutError:
            return Reply(error="TIMED_OUT")  # Google may still bill it, but we never learn its tokens
        except (httpx.HTTPError, ValueError) as error:
            return Reply(error=type(error).__name__)

        tokens = Tokens.from_usage(body.get("usage") or {})
        if body.get("status") != "completed":  # Such as "incomplete", when the answer was cut off
            return Reply(tokens=tokens, error=body.get("status") or "NO_STATUS")
        try:
            return Reply(answer=shape.model_validate_json(_text(body)), tokens=tokens)
        except ValidationError:  # Its message quotes the answer, so we keep only a code
            return Reply(tokens=tokens, error="WRONG_SHAPE")

    async def _save(self, case: CaseRef, *, task: str, model: str, reply: Reply, took_ms: int) -> None:
        try:
            await save_call(
                self._db,
                case,
                task=task,
                model=model,
                tokens=reply.tokens,
                took_ms=took_ms,
                error=reply.error,
            )
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError):
            logger.exception("Can't save the cost of %s", task)  # The answer still counts


async def open_llm(
    db: asyncpg.Pool, key: str, main_model: str = MAIN_MODEL, backup_model: str = BACKUP_MODEL
) -> LLM:
    await db.execute(SCHEMA)
    return LLM(db, key, main_model, backup_model)


def _error_code(response: httpx.Response) -> str:
    """Google's code, such as rate_limit_exceeded. Its message can quote the request, so we leave that out."""
    try:
        return str(response.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return f"HTTP_{response.status_code}"


def _text(body: dict) -> str:
    """The answer itself. Thinking comes in steps of its own."""
    return "".join(
        part.get("text") or ""
        for step in body.get("steps") or []
        if step.get("type") == "model_output"
        for part in step.get("content") or []
        if part.get("type") == "text"
    )
