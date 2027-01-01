"""Finds the transfers that took a victim's money."""

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta

import httpx

from app.cases.casefile import LOOK_AGAIN, Caller, CaseFile
from app.cases.understand import TRANSFER_ID, named_transfers
from app.engine.city import CityError
from app.engine.ledger import CASH, Entry, Transfer
from app.llm.client import LLMError
from app.llm.pdfs import read_pdf

SAME_ATTACK = timedelta(minutes=15)  # The crew empties an account in one go
SIZABLE = 1_000  # Taka
CLOSE_ENOUGH = 0.1  # Callers round their amounts


@dataclass(frozen=True)
class Theft:
    """The stolen transfers, and the caller whose report they fit."""

    transfers: tuple[Transfer, ...]
    victim: Caller

    @property
    def total(self) -> int:
        return sum(transfer.amount for transfer in self.transfers)

    @property
    def refs(self) -> frozenset[str]:
        return frozenset(transfer.ref for transfer in self.transfers)


def pick_stolen(statement: list[Entry], named: set[str], amount: int | None) -> list[Entry]:
    """The payments out of a victim's account that belong to the theft.

    A caller often names one transfer and misses the others, so payments to other strangers in the same minutes
    count too. Without a named transfer, the amount has to fit.
    """
    to_strangers = [entry for entry in statement if not entry.incoming and entry.first_time and entry.amount >= SIZABLE]
    anchors = [entry for entry in statement if entry.ref in named and not entry.incoming]
    if anchors:
        near = [entry for entry in to_strangers if any(abs(entry.at - a.at) <= SAME_ATTACK for a in anchors)]
        return sorted({entry.ref: entry for entry in [*anchors, *near]}.values(), key=lambda entry: entry.at)
    if amount is None or not to_strangers:
        return []
    if exact := [entry for entry in to_strangers if entry.amount == amount]:
        return exact[-1:]
    together = [entry for entry in to_strangers if to_strangers[-1].at - entry.at <= SAME_ATTACK]
    fits = abs(sum(entry.amount for entry in together) - amount) <= CLOSE_ENOUGH * amount
    return together if fits else []


async def find_theft(case: CaseFile) -> Theft | None:
    """Look in the bank's records first. Ask the caller only when those are not enough."""
    while case.minutes_left >= LOOK_AGAIN:
        callers = await case.callers()
        named = set().union(*(named_transfers(each.body, each.transfer_ref, each.facts) for each in callers))
        if theft := await _look_in_records(case, named, callers):
            return theft
        named |= await _ask_for_transfers(case, callers)
        if theft := await _look_in_records(case, named, callers):
            return theft
        await case.note("TRACE", "No transfer fits the report yet. Waiting for more details")
        while len(await case.callers()) == len(callers):  # A relative often writes before the victim does
            if case.minutes_left < LOOK_AGAIN:
                return None
            await case.something_new(minutes=LOOK_AGAIN)
    return None


async def saved_theft(case: CaseFile) -> Theft:
    """The theft that this case already found."""
    refs = await case.tools.db.fetchval("select stolen_refs from cases where case_key = $1", case.key)
    callers = await case.callers()
    transfers = tuple([await case.ledger.transfer(ref) for ref in refs])
    sources = {transfer.from_account for transfer in transfers}
    victim = next((caller for caller in callers if sources & set(caller.accounts)), callers[0])
    return Theft(transfers, victim)


async def _look_in_records(case: CaseFile, named: set[str], callers: list[Caller]) -> Theft | None:
    sources = {account_id: caller for caller in callers for account_id in caller.accounts}
    for ref in named:
        try:
            transfer = await case.ledger.transfer(ref)
        except CityError:
            continue  # The caller misread the number
        if transfer.from_account != CASH:
            sources.setdefault(transfer.from_account, callers[0])
    tonight = case.now - timedelta(hours=24)
    for account_id, caller in sources.items():
        statement = [entry for entry in await case.ledger.statement(account_id) if entry.at > tonight]
        if stolen := pick_stolen(statement, named, caller.facts.amount):
            return Theft(tuple([await case.ledger.transfer(entry.ref) for entry in stolen]), caller)
    return None


async def _ask_for_transfers(case: CaseFile, callers: list[Caller]) -> set[str]:
    """Ask for transfer ID and payment proof, returning as soon as either gives us a transfer ref."""
    questions = ("TRANSACTION_ID", "PAYMENT_PROOF")
    pending = {asyncio.create_task(case.ask(info, callers[0].message_id)) for info in questions}
    refs = await _read_files(case, [file for source in callers for file in source.files])
    try:
        while pending and not refs:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                answer = task.result()
                if not answer:
                    continue
                refs |= set(TRANSFER_ID.findall(answer.text))
                refs |= await _read_files(case, answer.files)
    finally:
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    return refs


async def _read_files(case: CaseFile, files: Iterable[dict]) -> set[str]:
    """Transfer ids on receipts and photos. A digit can be misread, so each one is looked up afterwards."""
    refs: set[str] = set()
    for file in {file["id"]: file for file in files}.values():
        try:
            pdf = await case.tools.city.download(case.run.run_id, file["url"])
            facts = await read_pdf(case.tools.llm, pdf, case.ref)
        except (LLMError, CityError, httpx.HTTPError):
            continue
        await case.note(
            "FILE", f"Read {file['id']}", result=facts.summary, evidence=[file["id"]], unsure=facts.unreadable
        )
        refs |= {payment.transfer_id for payment in facts.payments if payment.transfer_id}
    return refs
