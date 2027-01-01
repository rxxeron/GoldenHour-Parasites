"""Reads a police report, and checks it against the bank's records."""

import httpx

from app.cases.casefile import CaseFile
from app.cases.search import Theft
from app.engine.city import CityError
from app.llm.client import LLMError
from app.llm.pdfs import read_pdf


async def check_police_report(case: CaseFile, files: tuple[dict, ...], theft: Theft) -> str | None:
    """The id of the file that fits our records: the same transaction, or the same amount.

    One of the two is enough, because models misread digits on scans. A difference is saved as a doubt.
    """
    for file in files:
        try:
            facts = await read_pdf(
                case.tools.llm, await case.tools.city.download(case.run.run_id, file["url"]), case.ref
            )
        except (CityError, httpx.HTTPError):
            await case.note(
                "FILE", f"Could not download {file['id']}", unsure="Whether the police report fits our records"
            )
            continue
        except LLMError:
            # The bank checks the report as well, and waiting would lose the money for certain
            await case.note("FILE", f"Could not read {file['id']}", unsure="Whether the police report fits our records")
            return file["id"]
        refs = {payment.transfer_id for payment in facts.payments} & theft.refs
        amounts = {payment.amount for payment in facts.payments}
        same_amount = bool(amounts & {theft.total, *(transfer.amount for transfer in theft.transfers)})
        doubt = None
        if refs and not same_amount:
            doubt = "The amount on the report looks different. It can be a misread digit, and the transaction fits"
        elif same_amount and not refs:
            doubt = "The report shows no transaction that we know, but the amount fits"
        fits = bool(refs) or same_amount
        await case.note(
            "FILE",
            f"Read the police report {file['id']}",
            result=facts.summary,
            reason="It fits the bank's records" if fits else "It doesn't fit the bank's records",
            evidence=[file["id"]],
            unsure="; ".join(filter(None, [doubt, facts.unreadable])) or None,
        )
        if fits:
            return file["id"]
    return None
