"""Reads PDFs: callers' files and bank documents. Scans and photos have no text inside, so the LLM looks at the pages.

PDFium can't be used from two threads at once, so this runs on the event loop. A page takes less than 0.1 seconds.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO
from itertools import islice

import pypdfium2
from pydantic import BaseModel

from app.llm.client import Llm, LlmUnavailable, Purpose

MOST_PAGES = 5  # Of a caller's file
LONGEST_SIDE = 1_700  # Pixels. An A4 page then has 144 dots per inch
FULL_PAGE = 50  # Characters. A scan can carry a short stamp as text

COPY = (
    "Copy all the text on these pages exactly as it stands, from top to bottom and in its own language. Write "
    "headings, numbered points and tables as Markdown. Don't translate, shorten or correct anything. Write "
    "[unreadable] where you can't read something, and never guess a number or a date."
)


class CopiedText(BaseModel):
    text: str


async def read_pdf[Answer: BaseModel](
    llm: Llm, answer: type[Answer], task: str, pdf: bytes, purpose: Purpose
) -> Answer:
    """Turn a caller's PDF into `answer`. The LLM gets the text inside it, if any, and pictures of the pages."""
    with _opened(pdf) as document:
        text, pictures = "\n\n".join(_text_inside(document)), _pictures(document, MOST_PAGES)
    return await llm.read(answer, task, text or "The pages are in the pictures.", purpose, pictures)


async def pdf_text(llm: Llm, pdf: bytes, purpose: Purpose) -> str:
    """Everything a bank document says. Only a scan needs the LLM."""
    with _opened(pdf) as document:
        pages = _text_inside(document)
        if all(len(page) >= FULL_PAGE for page in pages):
            return "\n\n".join(pages)
        pictures = _pictures(document)
    return (await llm.read(CopiedText, COPY, "The pages are in the pictures.", purpose, pictures)).text


@contextmanager
def _opened(pdf: bytes) -> Iterator[pypdfium2.PdfDocument]:
    try:
        with pypdfium2.PdfDocument(pdf) as document:
            yield document
    except pypdfium2.PdfiumError as error:
        raise LlmUnavailable("The file is not a readable PDF") from error


def _text_inside(document: pypdfium2.PdfDocument) -> list[str]:
    return [page.get_textpage().get_text_bounded().strip() for page in document]


def _pictures(document: pypdfium2.PdfDocument, most: int | None = None) -> list[bytes]:
    pictures = []
    for page in islice(document, most):
        picture = BytesIO()
        page.render(scale=LONGEST_SIDE / max(page.get_size())).to_pil().convert("RGB").save(picture, "JPEG", quality=85)
        pictures.append(picture.getvalue())
    return pictures
