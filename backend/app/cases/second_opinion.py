"""Puts a theft to a decision model. Its answer is one sign among others, and never enough to freeze."""

from app.cases.casefile import CaseFile
from app.cases.search import Theft


async def second_opinion(case: CaseFile, theft: Theft) -> float | None:
    records = []
    for transfer in theft.transfers:
        payer = await case.ledger.account(transfer.from_account)
        payee = await case.ledger.account(transfer.to_account)
        statement = await case.ledger.statement(transfer.to_account)
        earlier = sum(entry.other == transfer.from_account and entry.at < transfer.at for entry in statement)
        months = ", ".join(f"{month.month}: {month.money_in} Tk in" for month in payee.months[1:])
        records.append(
            f"{transfer.at:%H:%M} {transfer.amount} Tk went from the {payer.type} account to a {payee.type} account "
            f"(owner {payee.owner or 'not shared'}, opened {payee.opened}), memo '{transfer.memo}'. "
            f"Earlier payments between the two: {earlier}. The payee's earlier months: {months or 'none'}."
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
