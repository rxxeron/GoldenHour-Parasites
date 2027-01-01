"""The only place that calls an LLM. It sets the time limit, tries a backup model and saves every cost."""

import asyncio
import json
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

# Measured on 1 January: Flash-Lite answers in 1 to 3 seconds, Helium in 2 to 17
MAIN_MODEL = "gemini-3.5-flash-lite"
BACKUP_MODEL = "gemini-helium"
MAX_OUTPUT_TOKENS = 16_000  # Stops a runaway answer. Thinking counts too
PAUSE = 2.0  # seconds before the last try
MOST_CALLS_AT_ONCE = 8  # Above this, providers start refusing

Thinking = Literal["minimal", "low", "medium", "high"]


class LLMError(Exception):
    """No model gave a usable answer. It names only models and error codes, never what a caller wrote."""


@dataclass(frozen=True)
class Spare:
    """A model from another provider, for when Google is down or refuses more calls.

    It speaks the OpenAI chat format. It gets only text, because it misread amounts on our test scans.
    """

    url: str
    key: str
    model: str
    thinking: str | None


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
        spare: Spare | None = None,
    ):
        for model in (main_model, backup_model, *([spare.model] if spare else [])):
            if model not in PRICES:
                raise ValueError(f"Add the price of {model} to app/llm/costs.py first")
        self._db = db
        self._order = (main_model, backup_model, main_model)
        self._spare = spare
        self._free = asyncio.Semaphore(MOST_CALLS_AT_ONCE)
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
        thinking: Thinking | None = "low",
        seconds: float = 15,
        only: str | None = None,
    ) -> Answer:
        """Ask the main model, then the others, then the main one again. `seconds` is the limit for each.

        With `only`, ask that one model, once.
        """
        request = {
            "system_instruction": instructions,
            "input": content,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": shape.model_json_schema(),
            },
            "generation_config": {"max_output_tokens": MAX_OUTPUT_TOKENS}
            | ({"thinking_level": thinking} if thinking else {}),
            "store": False,  # Google must not keep what callers write
        }
        errors: list[str] = []
        order = [only] if only else list(self._order)
        if self._spare and isinstance(content, str) and not only:
            order.insert(1, self._spare.model)
        deadline = time.monotonic() + (seconds if only else max(seconds * 2, seconds + 20))
        for model in order:
            remaining = deadline - time.monotonic()
            if errors and remaining <= 0.5:
                errors.append("DEADLINE_EXCEEDED")
                break
            if errors and len(errors) == len(order) - 1 and remaining > PAUSE + 1:
                await asyncio.sleep(PAUSE)
                remaining = deadline - time.monotonic()
            started = time.monotonic()
            reply = await self._call(model, request, shape, min(seconds, max(remaining, 1.0)), deadline)
            took_ms = round((time.monotonic() - started) * 1000)
            await self._save(case, task=task, model=model, reply=reply, took_ms=took_ms)
            if reply.answer is not None:
                return reply.answer
            logger.warning("%s: no answer from %s (%s)", task, model, reply.error)
            errors.append(f"{model} {reply.error}")
        raise LLMError(f"{task}: {', '.join(errors)}")

    async def _call[Answer: BaseModel](
        self, model: str, request: dict, shape: type[Answer], seconds: float, deadline: float
    ) -> Reply[Answer]:
        spare = self._spare if self._spare and self._spare.model == model else None
        try:
            async with asyncio.timeout(max(deadline - time.monotonic(), 0.5)), self._free:
                call_limit = min(seconds, max(deadline - time.monotonic(), 0.5))
                async with asyncio.timeout(call_limit):
                    if spare:
                        response = await self._ask_spare(spare, request)
                    else:
                        response = await self._http.post(URL, json={"model": model, **request})
            if not response.is_success:
                return Reply(error=_error_code(response))
            body = response.json()
            if not isinstance(body, dict):
                return Reply(error="BAD_JSON")
        except TimeoutError:
            return Reply(error="TIMED_OUT")  # Google may still bill it, but we never learn its tokens
        except (httpx.HTTPError, ValueError) as error:
            return Reply(error=type(error).__name__)

        if spare:
            body = _as_interaction(body)
        tokens = Tokens.from_usage(body.get("usage") or {})
        if body.get("status") != "completed":  # Such as "incomplete", when the answer was cut off
            return Reply(tokens=tokens, error=body.get("status") or "NO_STATUS")
        try:
            return Reply(answer=shape.model_validate_json(_text(body)), tokens=tokens)
        except ValidationError:  # Its message quotes the answer, so we keep only a code
            return Reply(tokens=tokens, error="WRONG_SHAPE")

    async def _ask_spare(self, spare: Spare, request: dict) -> httpx.Response:
        schema = request["response_format"]["schema"]
        instructions = (
            f"{request['system_instruction']}\n\nAnswer with JSON only, in this schema:\n{json.dumps(schema)}"
        )
        body = {
            "model": spare.model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": request["input"]},
            ],
            "max_tokens": MAX_OUTPUT_TOKENS,
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}},
        }
        if spare.thinking:
            body["reasoning_effort"] = spare.thinking
        headers = {"Authorization": f"Bearer {spare.key}", "x-goog-api-key": ""}  # Google's key is not for others
        return await self._http.post(f"{spare.url}/chat/completions", json=body, headers=headers)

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
    db: asyncpg.Pool,
    key: str,
    main_model: str = MAIN_MODEL,
    backup_model: str = BACKUP_MODEL,
    spare: Spare | None = None,
) -> LLM:
    await db.execute(SCHEMA)
    return LLM(db, key, main_model, backup_model, spare=spare)


def _as_interaction(chat: dict) -> dict:
    """Puts an OpenAI-style answer into the shape of Google's, so the rest of the code sees one format."""
    choice = (chat.get("choices") or [{}])[0]
    usage = chat.get("usage") or {}
    tokens_in = usage.get("prompt_tokens") or 0
    details = usage.get("prompt_tokens_details") or {}
    cached = details.get("cached_tokens") or usage.get("prompt_cache_hit_tokens") or 0
    # Thinking is billed as output, but some APIs count it only in the total
    tokens_out = max(usage.get("completion_tokens") or 0, (usage.get("total_tokens") or 0) - tokens_in)
    text = (choice.get("message") or {}).get("content") or ""
    return {
        "status": "completed" if choice.get("finish_reason") == "stop" else str(choice.get("finish_reason")),
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": text}]}],
        "usage": {
            "total_input_tokens": tokens_in,
            "total_cached_tokens": cached,
            "total_output_tokens": tokens_out,
        },
    }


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
