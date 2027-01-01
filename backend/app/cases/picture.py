"""What we know right now: where the stolen money is, and what each account on its way looks like."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.cases.casefile import CaseFile
from app.cases.corrections import Lesson, find_lesson, lessons_for, pattern_of
from app.cases.search import SIZABLE, Theft
from app.cases.suspicion import Assessment, Sign, Verdict, assess
from app.cases.tracing import Holding, Trail, follow
from app.engine.ledger import CASH, Account, Entry
from app.llm.messages import MessageFacts
from app.rules.library import ORDINARY_ACTIVITY

LIKELY, UNLIKELY = 0.9, 0.1  # A second opinion between these says nothing
SEMESTER_FEES_UNTIL = date(2027, 1, 31)  # NB-C16
UNIVERSITY = re.compile(r"universit|college|বিশ্ববিদ্যালয়|কলেজ", re.IGNORECASE)
ACCOUNT_BEHAVIOR_SIGNS = frozenset(
    {"LARGE_PAYMENT", "BUSIER_THAN_USUAL", "WAS_ASLEEP", "MANY_STRANGERS", "LEFT_AT_ONCE", "NEW_SIM"}
)


@dataclass(frozen=True)
class Picture:
    trail: Trail
    assessments: dict[str, Assessment]

    def verdict(self, account_id: str) -> Verdict:
        return self.assessments[account_id].verdict

    def reasons(self, verdict: Verdict | None = None) -> str:
        """Every account with its verdict and signs, or only those with one verdict."""
        return "; ".join(
            f"{each.account_id}: {each.verdict}, {each.reasons}"
            for each in self.assessments.values()
            if verdict in (None, each.verdict)
        )


async def look(case: CaseFile, theft: Theft, advice: float | None, notes: dict[str, Sign]) -> Picture:
    """Follow the money as it stands now, and judge every account it reached. `notes` has a sign for some of them."""
    statements: dict[str, list[Entry]] = {}

    async def statement_of(account_id: str) -> list[Entry]:
        if account_id not in statements:
            statements[account_id] = await case.ledger.statement(account_id)
        return statements[account_id]

    freezes = await case.held_money()

    def held(account_id: str, at: datetime) -> int:
        return sum(money.amount for money in freezes if money.account_id == account_id and money.since <= at)

    trail = await follow(list(theft.transfers), statement_of, held)
    await case.save_movements(trail.movements)
    paid_directly = {transfer.to_account for transfer in theft.transfers}
    lessons = await lessons_for(case.tools.db, case.key)
    case_bank = (await case.callers())[0].bank
    alone, patterns, learned = {}, {}, {}
    for account_id, holding in trail.holdings.items():
        account = await case.ledger.account(account_id)
        usual = ORDINARY_ACTIVITY.get(account.bank, {}).get(account.type)
        signs = assess(account, statements[account_id], holding.refs[0], usual, case.now).signs
        patterns[account_id] = pattern_of(account, signs)
        if lesson := find_lesson(lessons, patterns[account_id], {case_bank, account.bank}):
            learned[account_id] = lesson
            signs += (lesson.sign,)
        signs += await _semester_fee(case, account, statements[account_id])
        if account_id in paid_directly:  # The victim's own money came straight here
            signs += (_sign_from_report(theft.victim.facts, notes.get(account_id)), *_sign_from_advice(advice))
        initial = Assessment(account_id, signs)
        has_account_behavior = any(sign.name in ACCOUNT_BEHAVIOR_SIGNS for sign in signs)
        if initial.verdict is Verdict.CRIMINAL and not has_account_behavior and not (
            account_id in learned and learned[account_id].should_be == "CRIMINAL"
        ):
            signs += (Sign(-1, "the account itself shows no unusual behaviour yet"),)
        alone[account_id] = Assessment(account_id, signs)
    picture = Picture(trail, _judge_together(trail, alone))
    for holding in trail.holdings.values():
        account_id = holding.account_id
        await _write_down(case, holding, picture.assessments[account_id], patterns[account_id], learned.get(account_id))
    return picture


def _judge_together(trail: Trail, alone: dict[str, Assessment]) -> dict[str, Assessment]:
    """One clear mule makes the accounts around it more suspicious. Holdings are in the order the money moved."""
    judged = dict(alone)
    for account_id, holding in trail.holdings.items():
        criminal = {each.account_id for each in judged.values() if each.verdict is Verdict.CRIMINAL}
        signs = _signs_from_trail(trail, holding, criminal)
        judged[account_id] = Assessment(account_id, alone[account_id].signs + signs)
    return judged


def _signs_from_trail(trail: Trail, holding: Holding, criminal: set[str]) -> tuple[Sign, ...]:
    source = next(move.from_account for move in trail.movements if move.ref == holding.refs[0])
    if source in criminal:
        return (Sign(1, f"the money came straight on from {source}"),)
    paid_together = {move.to_account for move in trail.movements if move.from_account == source}
    if accomplices := sorted(criminal & paid_together - {holding.account_id}):
        return (Sign(1, f"the same attack also paid {accomplices[0]}, which looks criminal"),)
    return ()


def regrets_own_payment(facts: MessageFacts) -> bool:
    """By their own account they chose to pay, such as for goods that turned out bad."""
    return facts.wants == "UNDO_PAYMENT" or facts.how in ("BAD_PURCHASE", "WRONG_ACCOUNT")


def _sign_from_report(facts: MessageFacts, note: Sign | None) -> Sign:
    """Whether the caller's story fits the payment itself."""
    if regrets_own_payment(facts):
        return Sign(-2, "the caller describes a payment they chose to make and now regret", against_report=True)
    return note or Sign(1, "the caller's report fits the payment")


def _sign_from_advice(advice: float | None) -> tuple[Sign, ...]:
    if advice is not None and advice >= LIKELY:
        return (Sign(1, f"a decision model finds the theft {advice:.0%} likely"),)
    if advice is not None and advice <= UNLIKELY:
        return (Sign(-1, f"a decision model finds the theft only {advice:.0%} likely"),)
    return ()


async def _semester_fee(case: CaseFile, account: Account, statement: list[Entry]) -> tuple[Sign, ...]:
    """Students pay their university in December and January, often with money from others (NB-C16)."""
    if account.type != "STUDENT" or case.now.date() > SEMESTER_FEES_UNTIL:
        return ()
    tonight = case.now - timedelta(hours=24)
    for entry in statement:
        if entry.incoming or entry.other == CASH or entry.at < tonight or entry.amount < SIZABLE:
            continue
        payee = await case.ledger.account(entry.other)
        if payee.owner and UNIVERSITY.search(payee.owner):
            return (Sign(-4, "the money went on to a university, and semester fees are due until 31 January"),)
    return ()


async def _write_down(
    case: CaseFile, holding: Holding, assessment: Assessment, pattern: list[str], lesson: Lesson | None
) -> None:
    await case.note(
        "ASSESS",
        f"Checked {holding.account_id} at {holding.bank}, which got stolen money",
        result=f"{assessment.verdict} (score {assessment.score})",
        reason=assessment.reasons,
        evidence=[*holding.refs, holding.account_id],
        unsure=assessment.reasons if assessment.verdict is Verdict.UNSURE else None,
        pattern=pattern,
        correction_key=lesson.correction_key if lesson else None,
    )
