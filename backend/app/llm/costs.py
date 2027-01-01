"""What each LLM call cost. The admin panel reads it from the llm_calls table."""

from dataclasses import dataclass
from decimal import Decimal

import asyncpg


@dataclass(frozen=True)
class CaseRef:
    """What a call is for, so that its cost can be counted. A message is read before it has a case."""

    run_key: int | None = None
    case_key: int | None = None
    message_id: str | None = None


@dataclass(frozen=True)
class Price:
    """US dollars for a million tokens."""

    input: Decimal
    cached: Decimal
    output: Decimal


# Google's list on 1 January 2027: https://aistudio.google.com/docs/pricing
PRICES = {
    "gemini-4-neon": Price(Decimal("3.00"), Decimal("0.15"), Decimal("15.00")),
    "gemini-helium": Price(Decimal("1.50"), Decimal("0.075"), Decimal("7.50")),
    "gemini-3.5-flash-lite": Price(Decimal("0.30"), Decimal("0.03"), Decimal("2.50")),
    "gemini-decision-2": Price(Decimal("0.10"), Decimal("0.10"), Decimal("0")),
    "gemma-4-26b-a4b-it": Price(Decimal("0"), Decimal("0"), Decimal("0")),  # Google offers it only for free
    # On Modal
    "deepseek-ai/DeepSeek-V4.1-Flash-1214": Price(Decimal("0.25"), Decimal("0.005"), Decimal("1.00")),
    "moonshotai/Kimi-K3.2-Flash": Price(Decimal("0.30"), Decimal("0.30"), Decimal("1.20")),
}


@dataclass(frozen=True)
class Tokens:
    input: int = 0  # Cached ones included
    cached: int = 0
    output: int = 0  # Thinking included, because Google bills it as output

    @classmethod
    def from_usage(cls, usage: dict) -> "Tokens":
        return cls(
            input=usage.get("total_input_tokens") or 0,
            cached=usage.get("total_cached_tokens") or 0,
            output=(usage.get("total_output_tokens") or 0) + (usage.get("total_thought_tokens") or 0),
        )

    def cost(self, model: str) -> Decimal:
        price = PRICES[model]
        full_price = max(self.input - self.cached, 0)
        return (full_price * price.input + self.cached * price.cached + self.output * price.output) / 1_000_000


async def save_call(
    db: asyncpg.Pool, case: CaseRef, *, task: str, model: str, tokens: Tokens, took_ms: int, error: str | None
) -> None:
    await db.execute(
        """insert into llm_calls (run_key, case_key, message_id, task, model, input_tokens, cached_tokens,
                                  output_tokens, cost_usd, took_ms, error)
           values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)""",
        case.run_key,
        case.case_key,
        case.message_id,
        task,
        model,
        tokens.input,
        tokens.cached,
        tokens.output,
        tokens.cost(model),
        took_ms,
        error,
    )


async def add_message_cost_to_case(db: asyncpg.Pool, *, run_key: int, message_id: str, case_key: int) -> None:
    """Call this when a message gets its case, so that the case includes what reading the message cost."""
    await db.execute(
        "update llm_calls set case_key = $3 where run_key = $1 and message_id = $2 and case_key is null",
        run_key,
        message_id,
        case_key,
    )
