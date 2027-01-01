"""Works one theft, from the first message until the money is settled and everyone is told."""

import asyncio
import logging
from collections.abc import Coroutine

from app.cases import replies
from app.cases.casefile import LOOK_AGAIN, CaseFile
from app.cases.freezing import Freezer
from app.cases.notes import check_notes
from app.cases.picture import Picture, look, regrets_own_payment
from app.cases.proof import Proof
from app.cases.search import Theft, find_theft
from app.cases.second_opinion import second_opinion
from app.cases.suspicion import Verdict

logger = logging.getLogger(__name__)
WATCH_MINUTES = 30


class TheftCase:
    def __init__(self, case: CaseFile):
        self._case = case
        self._tasks: dict[str, asyncio.Task] = {}
        self._secured: dict[str, int] = {}

    async def work(self) -> None:
        theft = await find_theft(self._case)
        if theft is None:
            await self._close_without_transfer()
            return
        await self._case.save_theft(theft.transfers)
        proof = Proof(self._case, theft)
        try:
            proof.ask_at_once()
            picture = await self._recover(theft, proof)
            await self._close(theft, picture, proof)
        finally:
            proof.stop()
            for task in self._tasks.values():
                task.cancel()

    async def _recover(self, theft: Theft, proof: Proof) -> Picture:
        """Follow the money and freeze it wherever it stops, until nothing is left to do."""
        case = self._case
        advice = await second_opinion(case, theft)
        notes = {} if regrets_own_payment(theft.victim.facts) else await check_notes(case, theft, proof)
        picture = await look(case, theft, advice, notes)
        freezer = Freezer(case, proof, picture)
        while True:
            freezer.picture = picture
            temporary = {money.account_id for money in await case.held_money() if money.kind == "TEMPORARY"}
            loose_amounts = {
                account_id: amount
                for account_id in picture.trail.holdings
                if (amount := await freezer.loose_in(account_id))
            }
            loose = set(loose_amounts)
            for account_id in loose:
                self._start(f"watch {account_id}", self._watch(account_id))
            for account_id in loose | temporary:
                if account_id in temporary or picture.verdict(account_id) is Verdict.CRIMINAL:
                    loose_amount = loose_amounts.get(account_id, 0)
                    running = self._tasks.get(f"secure {account_id}")
                    if running is not None and not running.done():
                        continue
                    if account_id not in temporary and self._secured.get(account_id) == loose_amount:
                        continue
                    self._secured[account_id] = loose_amount
                    self._tasks[f"secure {account_id}"] = asyncio.create_task(self._run_secure(freezer, account_id))
            freezing = any(name.startswith("secure") and not task.done() for name, task in self._tasks.items())
            in_review = any(money.status == "UNDER_REVIEW" for money in await case.held_money())
            may_be_theft = not regrets_own_payment(theft.victim.facts)
            unsure = may_be_theft and any(picture.verdict(account_id) is Verdict.UNSURE for account_id in loose)
            if not (freezing or in_review or unsure) or case.minutes_left < LOOK_AGAIN:
                return picture
            await case.something_new(minutes=LOOK_AGAIN)
            picture = await look(case, theft, advice, notes)

    async def _run_secure(self, freezer: Freezer, account_id: str) -> None:
        try:
            await freezer.secure(account_id)
        except Exception:
            self._secured.pop(account_id, None)
            logger.exception("Securing %s failed; will retry on next look", account_id)

    def _start(self, name: str, work: Coroutine) -> None:
        """Each account is watched once and secured once at a time."""
        if name in self._tasks:
            work.close()
        else:
            self._tasks[name] = asyncio.create_task(work)

    async def _watch(self, account_id: str) -> None:
        """Hear at once when money leaves: from now on, each transfer comes as an event."""
        request = {"type": "WATCH_ACCOUNT", "account_id": account_id, "minutes": WATCH_MINUTES}
        await self._case.act(f"watch {account_id}", request)

    async def _close(self, theft: Theft, picture: Picture, proof: Proof) -> None:
        held = await self._case.held_money()
        permanent = [money for money in held if money.kind == "PERMANENT" and money.status == "ACTIVE"]
        saved = min(sum(money.amount for money in permanent), theft.total)
        for_now = min(sum(money.amount for money in held) - saved, theft.total - saved)
        evidence = [*(transfer.ref for transfer in theft.transfers), *picture.trail.holdings]
        if statement := proof.statement_in_hand:
            evidence.append(statement)
        language = theft.victim.facts.language
        no_theft = _report_is_contradicted(picture) and not picture.reasons(Verdict.CRIMINAL)
        if not held and (no_theft or _everyone_looks_honest(picture)):
            if no_theft:
                report = f"No freeze. The records don't support a theft of {theft.total:,} Tk. {picture.reasons()}"
                await self._case.close("REJECTED", replies.NOT_A_THEFT[language], report, evidence)
            else:
                report = f"{theft.total:,} Tk reached honest accounts, which may not be frozen. {picture.reasons()}"
                await self._case.close("LOST", replies.SPENT_HONESTLY[language], report, evidence)
            return
        frozen = ", ".join(f"{money.amount:,} Tk in {money.account_id} ({money.freeze_id})" for money in permanent)
        report = (
            f"{theft.total:,} Tk was stolen. Frozen: {frozen or 'nothing'}. Held only for now: {for_now:,} Tk. "
            f"Taken out as cash: {picture.trail.cashed_out:,} Tk. {picture.reasons()}"
        )
        opener = (await self._case.callers())[0]
        owns_stolen = opener.facts.own_account is not False and any(
            transfer.from_account in opener.accounts for transfer in theft.transfers
        )
        to_caller = (
            replies.money_result(language, saved, theft.total, for_now)
            if owns_stolen
            else replies.REPORT_RECEIVED[language]
        )
        await self._case.close(
            "RECOVERED" if saved >= theft.total else "PARTIAL" if saved else "LOST",
            to_caller,
            report,
            evidence,
            picture.reasons(Verdict.UNSURE) or None,
        )

    async def _close_without_transfer(self) -> None:
        caller = (await self._case.callers())[0]
        await self._case.close(
            "REJECTED",
            replies.NO_TRANSFER_FOUND[caller.facts.language],
            "No transfer fits the report, and the caller could not name one.",
            list(caller.accounts),
            unsure="Whether money was stolen at all: no transfer fits what the caller wrote",
        )


def _everyone_looks_honest(picture: Picture) -> bool:
    return all(each.verdict is Verdict.HONEST for each in picture.assessments.values())


def _report_is_contradicted(picture: Picture) -> bool:
    return any(sign.against_report for each in picture.assessments.values() for sign in each.signs)
