"""Someone wants frozen money back: check whose it is and where it came from, then release it or refuse."""

from pydantic import BaseModel

from app.cases import replies
from app.cases.casefile import Answer, Caller, CaseFile
from app.cases.suspicion import Assessment, Verdict, assess
from app.engine.ledger import Account, Entry, Freeze
from app.llm.client import LlmUnavailable
from app.rules.library import ORDINARY_ACTIVITY


class StoryCheck(BaseModel):
    """Does the owner's story fit the bank's records?"""

    fits_the_records: bool
    why: str  # One English sentence


TASK = """The owner of a bank account explains where some frozen money came from. Compare the explanation with the bank's
records. It fits when the payer, the amount and how often they pay agree with the records. A claim such as "my salary"
or "every month" doesn't fit when this payer never paid the account before. Small mistakes in spelling don't matter."""


class ReleaseCase:
    def __init__(self, case: CaseFile):
        self._case = case

    async def work(self) -> None:
        caller = (await self._case.callers())[0]
        language = caller.understood["language"]
        frozen = await self._frozen_money(caller)
        if not frozen:
            await self._case.close(
                "RELEASE_REFUSED",
                replies.NO_FREEZE_FOUND[language],
                "The caller asked for a release, but owns no account with frozen money.",
                list(caller.accounts),
            )
            return
        source = await self._case.ask("SOURCE_OF_MONEY", caller.message_id)
        released, kept, evidence = 0, [], [source.evidence_id] if source else []
        for account, freeze in frozen:
            reason = await self._reason_to_keep(caller, account, freeze, source)
            evidence.append(account.id)
            if reason is None:
                released += freeze.amount
            else:
                kept.append(f"{freeze.id} ({freeze.amount:,} Tk in {account.id}) stays: {reason}")
        if released:
            report = f"Released {released:,} Tk. {' '.join(kept)}".strip()
            await self._case.close("RELEASED", replies.released(language, released), report, evidence)
        else:
            await self._case.close("RELEASE_REFUSED", replies.RELEASE_REFUSED[language], "; ".join(kept), evidence)

    async def _frozen_money(self, caller: Caller) -> list[tuple[Account, Freeze]]:
        """Only the caller's own accounts: the login proves those, and nothing else."""
        accounts = [await self._case.ledger.account(account_id) for account_id in caller.accounts]
        return [
            (account, freeze)
            for account in accounts
            for freeze in account.freezes
            if freeze.status in ("ACTIVE", "UNDER_REVIEW")
        ]

    async def _reason_to_keep(
        self, caller: Caller, account: Account, freeze: Freeze, source: Answer | None
    ) -> str | None:
        """None when the money was released."""
        case = self._case
        statement = await case.ledger.statement(account.id)
        payment = next((e for e in reversed(statement) if e.incoming and e.amount >= freeze.amount), None)
        if payment is None:
            return "no payment of that size reached the account"
        usual = ORDINARY_ACTIVITY[account.bank].get(account.type)
        assessment = assess(account, statement, payment.ref, usual, case.now)
        fits, why = await self._story_fits(source, payment, statement)
        rule = await case.tools.rules.release_rule(case.run.run_key, account.bank, case.now)
        evidence = [payment.ref, account.id, *([source.evidence_id] if source else [])]
        release = fits and assessment.verdict is not Verdict.CRIMINAL
        await case.note(
            "DECISION",
            f"{'Release' if release else 'Keep'} the freeze of {freeze.amount:,} Tk in {account.id}",
            reason=f"{why}. {assessment.reasons}",
            documents=[rule.document],
            evidence=evidence,
            unsure=assessment.reasons if assessment.verdict is Verdict.UNSURE else None,
        )
        if not release:
            return f"{why}. {assessment.reasons}"
        request = {
            "type": "RELEASE_FREEZE",
            "freeze_id": freeze.id,
            "reason": _bank_reason(why, assessment),
            "evidence": evidence,
        }
        result = await case.act(f"release {freeze.id}", request)
        await case.note(
            "RELEASE",
            f"Asked {account.bank} to lift {freeze.id}",
            result=result["status"] if "reason" not in result else f"REJECTED: {result['reason']}",
            documents=[rule.document],
            evidence=evidence,
        )
        return None if result["status"] == "ACCEPTED" else f"the bank refused: {result['reason']}"

    async def _story_fits(self, source: Answer | None, payment: Entry, statement: list[Entry]) -> tuple[bool, str]:
        if source is None:
            return False, "the owner didn't say where the money came from"
        earlier = [e for e in statement if e.incoming and e.other == payment.other and e.at < payment.at]
        payer = await self._case.ledger.account(payment.other) if payment.other != "CASH" else None
        records = (
            f"The frozen payment: {payment.amount} Tk, memo '{payment.memo}', from {payer.owner if payer else 'cash'} "
            f"({payer.type if payer else 'cash'} account). Earlier payments from the same payer: "
            + (", ".join(f"{e.amount} Tk on {e.at:%d %b %Y} ('{e.memo}')" for e in earlier[-8:]) or "none")
        )
        material = f"The owner says: {source.text}\n\nThe bank's records: {records}"
        try:
            check = await self._case.tools.llm.read(
                StoryCheck, TASK, material, self._case.purpose("compare the owner's story with the records")
            )
            return check.fits_the_records, check.why.rstrip(".")
        except LlmUnavailable:
            regular = len(earlier) >= 2
            return regular, f"the payer paid this account {len(earlier)} times before"


def _bank_reason(why: str, assessment: Assessment) -> str:
    return f"{why}. {assessment.reasons}"[:500]
