"""Turns a caller's message into facts. The LLM only reads here: it never decides and never acts."""

import re
from typing import Literal

from pydantic import BaseModel

from app.llm.client import Llm, LlmUnavailable, Purpose

TRANSFER_ID = re.compile(r"\bTX-\d+\b")
BANGLA_LETTER = re.compile(r"[\u0980-\u09ff]")

Language = Literal["BANGLA", "BANGLISH", "ENGLISH"]


class Understanding(BaseModel):
    wants: Literal["STOLEN_MONEY", "LIFT_FREEZE", "ACCOUNT_DETAILS", "ANSWER", "NOTHING"]
    about_own_account: bool
    owner_name: str | None  # Whose account it is, when it isn't the caller's own
    amount: int | None  # The whole amount that was taken or is held, in Taka
    language: Language
    summary: str  # One English sentence for the bank officer
    unsure: str | None


TASK = """A bank customer in Bangladesh wrote this message in Bangla, Banglish (Bangla in Latin letters) or English.

`wants` is one of:
- STOLEN_MONEY: money was taken without permission, or sent because someone tricked them. Also when they report it for
  a relative.
- LIFT_FREEZE: money in an account is held or frozen, and they want it released.
- ACCOUNT_DETAILS: they want to be told a balance, payments, or whose account something is, even if they mention a
  worry about theft.
- ANSWER: any other question, for example about opening hours, charges, cards, loans or limits.
- NOTHING: a greeting, thanks, an advert or spam.

`amount`: "85 hajar" is 85000, "1,30,000" is 130000, "2 lakh" is 200000. Give the money that was lost or is held, never
a prize somebody promised. For several payments of the same size, give the total.
`summary`: one plain English sentence, without phone numbers.
`unsure`: what the message leaves open and matters for finding the money, or null."""


async def understand(llm: Llm, message: dict, has_frozen_money: bool, purpose: Purpose) -> Understanding:
    try:
        understood = await llm.read(Understanding, TASK, message["text"], purpose)
    except LlmUnavailable:
        return _from_records(message, has_frozen_money)
    return understood.model_copy(update=_corrections(understood, message))


def _corrections(understood: Understanding, message: dict) -> dict:
    """Two things code knows better than a model: the script, and who is logged in."""
    corrections = {}
    if BANGLA_LETTER.search(message["text"]):
        corrections["language"] = "BANGLA"
    elif understood.language == "BANGLA":
        corrections["language"] = "BANGLISH"
    if understood.owner_name and understood.owner_name.casefold() != message["customer"]["name"].casefold():
        corrections["about_own_account"] = False
    return corrections


def _from_records(message: dict, has_frozen_money: bool) -> Understanding:
    """Without an LLM, the bank's own data still says a lot: a named transfer, or money that is frozen."""
    text = message["text"]
    if message["transfer_ref"] or TRANSFER_ID.search(text):
        wants = "STOLEN_MONEY"
    else:
        wants = "LIFT_FREEZE" if has_frozen_money else "ANSWER"
    return Understanding(
        wants=wants,
        about_own_account=True,
        owner_name=None,
        amount=None,
        language="BANGLA" if BANGLA_LETTER.search(text) else "BANGLISH",
        summary="The message could not be read by an LLM, so it was sorted by the bank's records.",
        unsure="What exactly the caller wrote",
    )
