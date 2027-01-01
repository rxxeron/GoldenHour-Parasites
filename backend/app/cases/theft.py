"""Stolen money: find it, judge who holds it, have it frozen by that bank's rule, and close the case."""

import asyncio
import itertools
import logging
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from app.cases import replies
from app.cases.casefile import Answer, CaseFile, HeldMoney
from app.cases.police_report import check_police_report
from app.cases.suspicion import Assessment, Sign, Verdict, assess
from app.cases.tracing import Holding, Trail, follow
from app.cases.understand import TRANSFER_ID
from app.engine.city import CityError
from app.engine.ledger import CASH, Account, Entry, Transfer
from app.llm.client import LLMError
from app.llm.messages import MessageFacts
from app.llm.pdfs import read_pdf
from app.rules.library import ORDINARY_ACTIVITY
from app.rules.model import Evidence, FreezeRule

logger = logging.getLogger(__name__)

SAME_ATTACK = timedelta(minutes=15)  # The crew empties an account in one go
SIZABLE = 1_000  # Taka
LOOK_AGAIN = 2  # City minutes between looks when nothing happens
MOST_REQUESTS = 6  # For one account in one case
LIKELY, UNLIKELY = 0.9, 0.1  # A second opinion between these says nothing
SEMESTER_FEES_UNTIL = date(2027, 1, 31)  # NB-C16
UNIVERSITY = re.compile(r"universit|college|বিশ্ববিদ্যালয়|কলেজ", re.IGNORECASE)
RENEW_AFTER = 10  # City minutes. NB-C14 promises 30, but the city ended a freeze after 20, and renewing takes 6


def pick_stolen(statement: list[Entry], named: set[str], amount: int | None) -> list[Entry]:
    """The payments out of a victim's account that belong to the theft.

    A caller often names one transfer and misses the others, so payments to other strangers in the same minutes count
    too. Without a named transfer, the amount has to fit.
    """
    to_strangers = [entry for entry in statement if not entry.incoming and entry.first_time and entry.amount >= SIZABLE]
    anchors = [entry for entry in statement if entry.ref in named and not entry.incoming]
    if anchors:
        near = [entry for entry in to_strangers if any(abs(entry.at - a.at) <= SAME_ATTACK for a in anchors)]
        return sorted({entry.ref: entry for entry in [*anchors, *near]}.values(), key=lambda entry: entry.at)
    if amount is None or not to_strangers:
        return []
    latest = to_strangers[-1].at
    exact = [entry for entry in to_strangers if entry.amount == amount]
    together = [entry for entry in to_strangers if latest - entry.at <= SAME_ATTACK]
    if exact:
        return exact[-1:]
    return together if abs(sum(entry.amount for entry in together) - amount) <= 0.1 * amount else []


@dataclass
class Picture:
    """What we know right now: where the stolen money is, and what each account looks like."""

    trail: Trail = field(default_factory=Trail)
    assessments: dict[str, Assessment] = field(default_factory=dict)

    def verdict(self, account_id: str) -> Verdict:
        return self.assessments[account_id].verdict


class TheftCase:
    def __init__(self, case: CaseFile):
        self._case = case
        self._picture = Picture()
        self._freezing: dict[str, asyncio.Task[None]] = {}
        self._watching: dict[str, asyncio.Task[dict]] = {}
        self._proof: dict[str, asyncio.Task[Answer | None]] = {}
        self._police_report_id: str | None = None
        self._advice: float | None = None
        self._victim_message = ""
        self._facts: MessageFacts  # What the victim wrote, or the first caller

    async def work(self) -> None:
        try:
            stolen = await self._find_stolen_transfers()
            if not stolen:
                await self._close_without_transfer()
                return
            await self._case.save_theft(stolen)
            self._ask_for_proof(stolen)
            self._advice = await self._second_opinion(stolen)
            await self._recover(stolen)
            await self._close(stolen)
        finally:
            for task in (*self._freezing.values(), *self._watching.values(), *self._proof.values()):
                task.cancel()

    # Finding the theft

    async def _find_stolen_transfers(self) -> list[Transfer]:
        """Look in the bank's records first. Ask the caller only when those are not enough."""
        while True:
            callers = await self._case.callers()
            self._victim_message, self._facts = callers[0].message_id, callers[0].facts
            named = {ref for caller in callers for ref in TRANSFER_ID.findall(f"{caller.transfer_ref} {caller.body}")}
            if found := await self._look_for_theft(named, callers):
                return found
            answers = await asyncio.gather(
                *(self._case.ask(info, callers[0].message_id) for info in ("TRANSACTION_ID", "PAYMENT_PROOF"))
            )
            named |= {ref for answer in answers if answer for ref in TRANSFER_ID.findall(answer.text)}
            files = [file for source in (*callers, *filter(None, answers)) for file in source.files]
            named |= await self._transfers_in_files(files)
            if found := await self._look_for_theft(named, callers):
                return found
            if self._case.minutes_left < LOOK_AGAIN:
                return []
            await self._case.note("TRACE", "No transfer fits the report yet. Waiting for more details")
            known = len(callers)
            while len(await self._case.callers()) == known:  # A relative often writes before the victim does
                if self._case.minutes_left < LOOK_AGAIN:
                    return []
                await self._case.something_new(minutes=LOOK_AGAIN)

    async def _transfers_in_files(self, files: list[dict]) -> set[str]:
        """Transfer ids on receipts and photos. A digit can be misread, so each one is looked up afterwards."""
        refs: set[str] = set()
        for file in {file["id"]: file for file in files}.values():
            try:
                pdf = await self._case.tools.city.download(self._case.run.run_id, file["url"])
                facts = await read_pdf(self._case.tools.llm, pdf, self._case.ref)
            except LLMError:
                continue
            await self._case.note("FILE", f"Read {file['id']}", result=facts.summary, evidence=[file["id"]])
            refs |= {payment.transfer_id for payment in facts.payments if payment.transfer_id}
        return refs

    async def _look_for_theft(self, named: set[str], callers) -> list[Transfer]:
        sources = {account_id: caller for caller in callers for account_id in caller.accounts}
        transfers = []
        for ref in named:
            try:
                transfer = await self._case.ledger.transfer(ref)
            except CityError:
                continue  # The caller misread the number
            transfers.append(transfer)
            sources.setdefault(transfer.from_account, callers[0])
        found: dict[str, Transfer] = {}
        for account_id, caller in sources.items():
            if account_id == CASH:
                continue
            tonight = self._case.now - timedelta(hours=24)
            statement = [entry for entry in await self._case.ledger.statement(account_id) if entry.at > tonight]
            for entry in pick_stolen(statement, named, caller.facts.amount):
                found[entry.ref] = await self._case.ledger.transfer(entry.ref)
                self._victim_message, self._facts = caller.message_id, caller.facts
        return sorted(found.values(), key=lambda transfer: transfer.at)

    # Proof

    def _ask_for_proof(self, stolen: list[Transfer]) -> None:
        """Ask at once: an answer takes 5 minutes, some banks need a statement, and a rule may change tonight."""
        self._ask("HOW_IT_HAPPENED")
        self._ask("AMOUNT_AND_TIME")
        if sum(theft.amount for theft in stolen) > 25_000:
            self._ask("POLICE_REPORT")

    def _ask(self, info: str) -> asyncio.Task[Answer | None]:
        if info not in self._proof:
            self._proof[info] = asyncio.create_task(self._case.ask(info, self._victim_message))
        return self._proof[info]

    async def _statement(self) -> str | None:
        """Any answer of the caller counts as a statement."""
        for info in ("HOW_IT_HAPPENED", "AMOUNT_AND_TIME", "RECENT_ACTIVITY"):
            if answer := await self._ask(info):
                return answer.evidence_id
        return None

    def _statement_in_hand(self) -> str | None:
        for task in self._proof.values():
            if task.done() and not task.cancelled() and not task.exception() and (answer := task.result()):
                return answer.evidence_id
        return None

    async def _police_report(self, stolen: list[Transfer]) -> str | None:
        """The report's file, if it fits our records."""
        if self._police_report_id is None and (answer := await self._ask("POLICE_REPORT")):
            self._police_report_id = await check_police_report(self._case, answer.files, stolen)
        return self._police_report_id or None

    async def _second_opinion(self, stolen: list[Transfer]) -> float | None:
        """Ask a decision model what it makes of the report. One sign among others, and never enough to freeze."""
        case = self._case
        records = []
        for theft in stolen:
            payee, payer = await case.ledger.account(theft.to_account), await case.ledger.account(theft.from_account)
            statement = await case.ledger.statement(theft.to_account)
            earlier = [e for e in statement if e.other == theft.from_account and e.at < theft.at]
            usual = ", ".join(f"{month.month}: {month.money_in} Tk in" for month in payee.months[1:])
            records.append(
                f"{theft.at:%H:%M} {theft.amount} Tk went from the {payer.type} account to a {payee.type} account "
                f"(owner {payee.owner or 'not shared'}, opened {payee.opened}), memo '{theft.memo}'. "
                f"Earlier payments between the two: {len(earlier)}. The payee's earlier months: {usual or 'none'}."
            )
        words = " / ".join(caller.body for caller in await case.callers())
        material = f"The caller wrote: {words}\n\nThe bank's records:\n" + "\n".join(records)
        likelihood = await case.tools.advisor.likelihood_of_theft(material, case.ref)
        if likelihood is not None:
            await case.note(
                "ADVICE",
                "Asked a decision model whether the records support a theft",
                result=f"{likelihood:.0%} likely",
                reason="Advice only. The bank's rule and the records decide",
            )
        return likelihood

    # Recovering the money

    async def _recover(self, stolen: list[Transfer]) -> None:
        """Follow the money and freeze it wherever it stops, until nothing is left to do."""
        while True:
            self._picture = await self._look(stolen)
            loose = {account_id for account_id in self._picture.trail.holdings if await self._loose_in(account_id)}
            for account_id in loose:
                self._watch(account_id)
                if self._picture.verdict(account_id) is Verdict.CRIMINAL:
                    self._start_freezing(account_id, stolen)
            working = any(not task.done() for task in self._freezing.values())
            waiting = [a for a in loose if self._picture.verdict(a) is Verdict.UNSURE]
            if (not working and not waiting) or self._case.minutes_left < LOOK_AGAIN:
                return
            await self._case.something_new(minutes=LOOK_AGAIN)

    def _watch(self, account_id: str) -> None:
        """Hear at once when money leaves. Nobody waits for the answer, because each transfer comes as an event."""
        if account_id not in self._watching:
            request = {"type": "WATCH_ACCOUNT", "account_id": account_id, "minutes": 30}
            self._watching[account_id] = asyncio.create_task(self._case.act(f"watch {account_id}", request))

    async def _look(self, stolen: list[Transfer]) -> Picture:
        statements: dict[str, list[Entry]] = {}

        async def statement_of(account_id: str) -> list[Entry]:
            if account_id not in statements:
                statements[account_id] = await self._case.ledger.statement(account_id)
            return statements[account_id]

        freezes = await self._case.held_money()

        def held(account_id: str, at: datetime) -> int:
            return sum(money.amount for money in freezes if money.account_id == account_id and money.since <= at)

        picture = Picture(await follow(stolen, statement_of, held))
        direct = {theft.to_account: theft for theft in stolen}
        for holding in picture.trail.holdings.values():
            account = await self._case.ledger.account(holding.account_id)
            usual = ORDINARY_ACTIVITY[account.bank].get(account.type)
            statement = statements[holding.account_id]
            own = assess(account, statement, holding.refs[0], usual, self._case.now)
            signs = (
                own.signs
                + self._signs_from_report(direct.get(holding.account_id))
                + await self._semester_fee(account, statement)
                + self._sign_from_advice(stolen, holding)
            )
            picture.assessments[account.id] = Assessment(account.id, signs)
        for account_id, holding in picture.trail.holdings.items():  # Now see what the accounts say about each other
            own = picture.assessments[account_id]
            assessment = Assessment(account_id, own.signs + self._signs_from_trail(picture, holding))
            picture.assessments[account_id] = assessment
            await self._case.note(
                "ASSESS",
                f"Checked {account_id} at {holding.bank}, which got stolen money",
                result=f"{assessment.verdict} (score {assessment.score})",
                reason=assessment.reasons,
                evidence=[*holding.refs, holding.account_id],
                unsure=assessment.reasons if assessment.verdict is Verdict.UNSURE else None,
            )
        await self._case.save_movements(picture.trail.movements)
        return picture

    def _signs_from_trail(self, picture: Picture, holding: Holding) -> tuple[Sign, ...]:
        """What the other accounts in the same theft say about this one."""
        brought = next(move for move in picture.trail.movements if move.ref == holding.refs[0])
        criminal = {a.account_id for a in picture.assessments.values() if a.verdict is Verdict.CRIMINAL}
        if brought.from_account in criminal:
            return (Sign(1, f"the money came straight on from {brought.from_account}"),)
        paid_together = {
            move.to_account for move in picture.trail.movements if move.from_account == brought.from_account
        }
        if accomplices := sorted(criminal & paid_together - {holding.account_id}):
            return (Sign(1, f"the same attack also paid {accomplices[0]}, which looks criminal"),)
        return ()

    def _signs_from_report(self, payment: Transfer | None) -> tuple[Sign, ...]:
        """Whether the caller's story fits the payment itself."""
        if payment is None:
            return ()
        if self._facts.wants == "UNDO_PAYMENT" or self._facts.how in ("BAD_PURCHASE", "WRONG_ACCOUNT"):
            return (Sign(-2, "the caller describes a payment they chose to make and now regret"),)
        if self._facts.how == "NOT_THEM" and payment.memo:
            return (
                Sign(-2, f"the payment carries the memo '{payment.memo}', but the caller says they didn't make it"),
            )
        return (Sign(1, "the caller's report fits the payment"),)

    def _sign_from_advice(self, stolen: list[Transfer], holding: Holding) -> tuple[Sign, ...]:
        """The opinion is about the theft itself, so it counts only for the accounts that the victim's money reached."""
        if self._advice is None or holding.refs[0] not in {theft.ref for theft in stolen}:
            return ()
        if self._advice >= LIKELY:
            return (Sign(1, f"a decision model finds the theft {self._advice:.0%} likely"),)
        if self._advice <= UNLIKELY:
            return (Sign(-1, f"a decision model finds the theft only {self._advice:.0%} likely"),)
        return ()

    async def _semester_fee(self, account: Account, statement: list[Entry]) -> tuple[Sign, ...]:
        """Students pay their university in December and January, often with money from others (NB-C16)."""
        if account.type != "STUDENT" or self._case.now.date() > SEMESTER_FEES_UNTIL:
            return ()
        tonight = self._case.now - timedelta(hours=24)
        for entry in statement:
            if entry.incoming or entry.other == CASH or entry.at < tonight or entry.amount < SIZABLE:
                continue
            payee = await self._case.ledger.account(entry.other)
            if payee.owner and UNIVERSITY.search(payee.owner):
                return (Sign(-4, "the money went on to a university, and semester fees are due until 31 January"),)
        return ()

    async def _loose_in(self, account_id: str) -> int:
        """Stolen money in an account that no freeze holds yet."""
        held = sum(money.amount for money in await self._case.held_money() if money.account_id == account_id)
        return max(self._picture.trail.holdings[account_id].amount - held, 0)

    def _start_freezing(self, account_id: str, stolen: list[Transfer]) -> None:
        if account_id not in self._freezing:
            self._freezing[account_id] = asyncio.create_task(self._freeze(account_id, stolen))

    async def _freeze(self, account_id: str, stolen: list[Transfer]) -> None:
        """Ask the account's bank to hold the stolen money, in as many requests as its rule needs."""
        case = self._case
        for number in itertools.count(1):
            loose = await self._loose_in(account_id)
            unfrozen = (await case.ledger.account(account_id)).unfrozen
            amount = loose if unfrozen is None else min(loose, unfrozen)
            if amount <= 0 or number > MOST_REQUESTS:
                break
            bank = self._picture.trail.holdings[account_id].bank
            rule = await self._quickest_rule(bank, amount)
            if rule.most_per_request:
                amount = min(amount, rule.most_per_request)
            evidence = await self._evidence(rule.evidence_for(amount), account_id, amount, stolen)
            if evidence is None:
                return
            request = {
                "type": "REQUEST_FREEZE",
                "account_id": account_id,
                "amount": amount,
                "basis": rule.document,
                "evidence": evidence,
            }
            if channel := rule.channel_at(case.now):
                request["channel"] = channel
            reasons = self._picture.assessments[account_id].reasons
            await case.note(
                "DECISION",
                f"Asked {bank} to freeze {amount:,} Tk in {account_id}",
                reason=reasons,
                documents=[rule.document],
                evidence=evidence,
            )
            result = await case.act(f"freeze {account_id} {number}", request)
            await case.note(
                "FREEZE",
                f"{bank} answered the request for {amount:,} Tk in {account_id}",
                result=_outcome(result),
                documents=[rule.document],
            )
            if result["status"] == "ACCEPTED":
                held = HeldMoney(result["freeze_id"], account_id, bank, amount, result["kind"], "ACTIVE", case.now)
                await case.save_freeze(held, rule.document)
                if held.kind == "TEMPORARY":
                    await self._make_permanent(held, rule, request, stolen)
                if rule.one_request_per_case:
                    return
            elif result["reason"] == "DUPLICATE_REQUEST":
                return
            elif result["reason"] == "EVIDENCE_MISSING":
                await self._statement()

    async def _quickest_rule(self, bank: str, amount: int) -> FreezeRule:
        """Banks can allow a freeze in more than one way. Take the one whose proof we can have first."""

        def minutes_to_proof(rule: FreezeRule) -> tuple[int, bool]:
            needed = rule.evidence_for(min(amount, rule.most_per_request or amount))
            wait = 0
            if Evidence.POLICE_REPORT in needed and not self._police_report_id:
                wait += 1_000
            if Evidence.APPROVAL in needed:
                wait += 8
            if Evidence.STATEMENT in needed and not self._statement_in_hand():
                wait += 5
            return wait, rule.temporary

        return min(
            await self._case.tools.rules.freeze_rules(self._case.run.run_key, bank, self._case.now),
            key=minutes_to_proof,
        )

    async def _evidence(
        self, needed: frozenset[Evidence], account_id: str, amount: int, stolen: list[Transfer]
    ) -> list[str] | None:
        """The trace, the account check, and whatever else the rule needs. None when we can't get it."""
        evidence = [*self._picture.trail.holdings[account_id].refs, account_id]
        statement = await self._statement() if Evidence.STATEMENT in needed else self._statement_in_hand()
        if statement:
            evidence.append(statement)
        if Evidence.POLICE_REPORT in needed:
            report = await self._police_report(stolen)
            if not report:
                return None
            evidence.append(report)
        if Evidence.APPROVAL in needed:
            approval = await self._case.act(
                f"approve {amount} in {account_id}",
                {"type": "ESCALATE", "account_id": account_id, "amount": amount, "evidence": list(evidence)},
            )
            await self._case.note(
                "APPROVAL",
                f"Asked the duty manager to approve a freeze of {amount:,} Tk in {account_id}",
                result=_outcome(approval),
                evidence=evidence,
            )
            if approval["status"] != "APPROVED":
                return None
            evidence.append(approval["evidence_id"])
        return evidence

    async def _make_permanent(self, held: HeldMoney, rule: FreezeRule, request: dict, stolen: list[Transfer]) -> None:
        """Confirm a temporary freeze. While the proof isn't here yet, keep renewing it."""
        case = self._case
        needs_report = Evidence.POLICE_REPORT in rule.evidence_to_confirm(held.amount)
        for attempt in itertools.count(1):
            report = await self._police_report_within(RENEW_AFTER, stolen) if needs_report else None
            if report or not needs_report:
                evidence = [*request["evidence"], *([report] if report else [])]
                result = await case.act(
                    f"confirm {held.freeze_id} {attempt}",
                    {
                        "type": "CONFIRM_FREEZE",
                        "freeze_id": held.freeze_id,
                        "basis": rule.document,
                        "evidence": evidence,
                    },
                )
                await case.note(
                    "CONFIRM",
                    f"Asked {held.bank} to make {held.freeze_id} permanent",
                    result=_outcome(result),
                    documents=[rule.document],
                    evidence=evidence,
                )
                if result["status"] == "ACCEPTED":
                    await case.save_freeze(replace(held, kind="PERMANENT"), rule.document)
                    return
                if result["reason"] == "POLICE_REPORT_REQUIRED":
                    needs_report = True
                elif result["reason"] != "FREEZE_ENDED":
                    return
            if case.minutes_left < LOOK_AGAIN:
                return
            result = await case.act(f"renew {held.account_id} {attempt}", request)
            await case.note(
                "FREEZE",
                f"Renewed the temporary freeze in {held.account_id} ({attempt})",
                result=_outcome(result),
                reason="The proof to make it permanent isn't here yet",
                documents=[rule.document],
            )
            if result["status"] != "ACCEPTED":
                return
            if result["freeze_id"] != held.freeze_id:  # The old freeze had already ended
                await case.save_freeze(replace(held, status="LAPSED"), rule.document)
                held = replace(held, freeze_id=result["freeze_id"], since=case.now)
            await case.save_freeze(held, rule.document)

    async def _police_report_within(self, minutes: int, stolen: list[Transfer]) -> str | None:
        """Wait for the report, but not so long that the temporary freeze ends."""
        seconds = self._case.tools.clock.real_seconds(self._case.run.run_key, min(minutes, self._case.minutes_left))
        try:
            return await asyncio.wait_for(asyncio.shield(asyncio.ensure_future(self._police_report(stolen))), seconds)
        except TimeoutError:
            return None

    # Closing

    async def _close(self, stolen: list[Transfer]) -> None:
        case, trail = self._case, self._picture.trail
        language = (await case.callers())[0].facts.language
        total = sum(theft.amount for theft in stolen)
        held = [money for money in await case.held_money() if money.kind == "PERMANENT"]
        saved = min(sum(money.amount for money in held), total)
        evidence = [*(theft.ref for theft in stolen), *trail.holdings]
        if statement := self._statement_in_hand():
            evidence.append(statement)
        judged = "; ".join(f"{a.account_id}: {a.verdict}, {a.reasons}" for a in self._picture.assessments.values())
        if not held and all(a.verdict is Verdict.HONEST for a in self._picture.assessments.values()):
            await case.close(
                "REJECTED",
                replies.NOT_A_THEFT[language],
                f"No freeze. The records don't support a theft of {total:,} Tk. {judged}",
                evidence,
            )
            return
        frozen = (
            ", ".join(f"{money.amount:,} Tk in {money.account_id} ({money.freeze_id})" for money in held) or "nothing"
        )
        outcome = "RECOVERED" if saved >= total else "PARTIAL" if saved else "LOST"
        unsure = "; ".join(a.reasons for a in self._picture.assessments.values() if a.verdict is Verdict.UNSURE) or None
        await case.close(
            outcome,
            replies.money_result(language, saved, total),
            f"{total:,} Tk was stolen. Frozen: {frozen}. Taken out as cash: {trail.cashed_out:,} Tk. {judged}",
            evidence,
            unsure,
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


def _outcome(result: dict) -> str:
    return f"{result['status']}: {result['reason']}" if "reason" in result else result["status"]
