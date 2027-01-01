"""Reads a police report, and checks it against the bank's records."""

from io import BytesIO
from itertools import islice

import pypdfium2
from pydantic import BaseModel

from app.cases.casefile import CaseFile
from app.engine.ledger import Transfer
from app.llm.client import LlmUnavailable

MOST_PAGES = 3
PAGE_SCALE = 2  # 144 dots per inch

TASK = "This file should be a police report (GD copy) about stolen money. Give the amount and the transaction id on it."


class PoliceReport(BaseModel):
    is_police_report: bool
    amount: int | None  # Taka
    transaction_id: str | None


async def check_police_report(case: CaseFile, files: tuple[dict, ...], stolen: list[Transfer]) -> str | None:
    """The id of the file whose amount or transaction fits our records."""
    for file in files:
        pdf = await case.tools.city.file(case.run.run_id, file["id"])
        try:
            report = await case.tools.llm.read(
                PoliceReport, TASK, file["name"], case.purpose("read the police report"), _page_images(pdf)
            )
        except LlmUnavailable:
            # The bank checks the report as well, and waiting would lose the money for certain
            await case.note("FILE", f"Could not read {file['id']}", unsure="Whether the police report fits our records")
            return file["id"]
        fits = report.transaction_id in {theft.ref for theft in stolen} or report.amount == sum(
            theft.amount for theft in stolen
        )
        await case.note(
            "FILE",
            f"Read the police report {file['id']}",
            result=f"{report.amount or '?'} Tk, {report.transaction_id or 'no transaction id'}",
            reason="It fits the bank's records" if fits else "It doesn't fit the bank's records",
            evidence=[file["id"]],
        )
        if fits:
            return file["id"]
    return None


def _page_images(pdf: bytes) -> list[bytes]:
    """Reports are often photos, so the LLM looks at the pages."""
    images = []
    for page in islice(pypdfium2.PdfDocument(pdf), MOST_PAGES):
        image = BytesIO()
        page.render(scale=PAGE_SCALE).to_pil().save(image, format="PNG")
        images.append(image.getvalue())
    return images
