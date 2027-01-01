"""Reads a caller's message, and still sorts it when no model answers."""

import logging
import re
from datetime import datetime

from app.llm.client import LLM, LLMError
from app.llm.costs import CaseRef
from app.llm.messages import MessageFacts, read_message

logger = logging.getLogger(__name__)

TRANSFER_ID = re.compile(r"\bTX-\d+\b")
BANGLA_LETTER = re.compile(r"[\u0980-\u09ff]")


def named_transfers(text: str, transfer_ref: str | None, facts: MessageFacts) -> set[str]:
    """Every transfer the caller names, also when written as "tx 7043816" or with Bangla digits."""
    refs = {*TRANSFER_ID.findall(text), transfer_ref, *(payment.transfer_id for payment in facts.payments)}
    return refs - {None}


async def understand(llm: LLM, message: dict, has_frozen_money: bool, case: CaseRef) -> MessageFacts:
    text = message["text"]
    try:
        facts = await read_message(llm, text, case, at=datetime.fromisoformat(message["at"]))
    except LLMError as error:
        logger.warning("Sorting %s by the bank's records: %s", message["id"], error)
        return _from_records(message, has_frozen_money)
    # Two things code knows better than a model: the script, and who is logged in
    corrections: dict = {}
    if BANGLA_LETTER.search(text):
        corrections["language"] = "BANGLA"
    elif facts.language == "BANGLA":
        corrections["language"] = "BANGLISH"
    if facts.owner_name and facts.owner_name.casefold() != message["customer"]["name"].casefold():
        corrections["own_account"] = False
    return facts.model_copy(update=corrections)


def _from_records(message: dict, has_frozen_money: bool) -> MessageFacts:
    """The bank's own data still says a lot: a transfer the caller named, or money that is frozen."""
    text = message["text"]
    if message["transfer_ref"] or TRANSFER_ID.search(text):
        wants = "REPORT_THEFT"
    else:
        wants = "LIFT_FREEZE" if has_frozen_money else "OTHER"
    return MessageFacts(
        language="BANGLA" if BANGLA_LETTER.search(text) else "BANGLISH",
        summary="No model could read the message, so it was sorted by the bank's records.",
        wants=wants,
        how=None,
        own_account=None,
        accounts=[],
        payments=[],
        codes=[],
        source_of_money=None,
        question=None,
        unsure="What exactly the caller wrote",
        gives_orders=False,
    )
