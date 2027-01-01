"""What must hold when a model is slow, busy or wrong. No test calls a real model."""

import asyncio
import json
from decimal import Decimal
from io import BytesIO

import httpx
import pypdfium2
import pytest
from pydantic import BaseModel

from app.llm import client, pdfs
from app.llm.client import Llm, LlmUnavailable, Model, Purpose
from app.llm.pdfs import pdf_text, read_pdf

MODELS = (
    Model("http://main.test", "key", "main", usd_in=0.30, usd_out=2.50),
    Model("http://backup.test", "key", "backup", usd_in=1.50, usd_out=7.50),
)
PURPOSE = Purpose("test")
PHONE = "01700-123456"
SLOW = "SLOW"


class Answer(BaseModel):
    number: int


class FakeModels(httpx.AsyncBaseTransport):
    """Gives the prepared replies in order, and keeps every request."""

    def __init__(self, *replies: httpx.Response | str):
        self._replies = list(replies)
        self.requests: list[dict] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        reply = self._replies.pop(0)
        if reply == SLOW:
            await asyncio.sleep(60)
        return reply

    @property
    def asked(self) -> list[str]:
        return [request["model"] for request in self.requests]

    @property
    def material(self) -> list[dict]:
        return self.requests[0]["messages"][1]["content"]


def answer(content: dict | str) -> httpx.Response:
    """1,000 tokens in, 60 out, and 40 more of thinking that only the total counts."""
    text = content if isinstance(content, str) else json.dumps(content)
    usage = {"prompt_tokens": 1_000, "completion_tokens": 60, "total_tokens": 1_100}
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": usage})


def failure(status: int) -> httpx.Response:
    return httpx.Response(status, json=[{"error": {"message": f"Can't read: call from {PHONE}"}}])


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(client, "PAUSE", 0)
    monkeypatch.setattr(client, "TIME_LIMIT", 0.5)


@pytest.fixture
async def connect(db):
    opened = []

    def build(models: FakeModels) -> Llm:
        opened.append(Llm(db, MODELS, transport=models))
        return opened[-1]

    yield build
    for llm in opened:
        await llm.close()


async def ask(llm: Llm) -> Answer:
    return await llm.read(Answer, "Count.", f"call from {PHONE}", PURPOSE)


async def test_the_cost_is_saved_with_the_thinking(connect, db):
    assert (await ask(connect(FakeModels(answer({"number": 7}))))).number == 7
    call = await db.fetchrow("select * from llm_calls")
    assert (call["run_key"], call["model"], call["tokens_in"], call["tokens_out"]) == (None, "main", 1_000, 100)
    assert call["cost_usd"] == Decimal("0.00055")


@pytest.mark.parametrize("bad", [SLOW, failure(400), failure(503), httpx.Response(200, text="<html>")])
async def test_the_backup_takes_over(connect, bad):
    models = FakeModels(bad, answer({"number": 8}))
    async with asyncio.timeout(3):
        assert (await ask(connect(models))).number == 8
    assert models.asked == ["main", "backup"]


@pytest.mark.parametrize("useless", ['{"number":', '{"number": "many"}', "I can't help with that"])
async def test_a_useless_answer_is_not_used_but_its_cost_counts(connect, db, useless):
    assert (await ask(connect(FakeModels(answer(useless), answer({"number": 9}))))).number == 9
    assert await db.fetchval("select count(*) from llm_calls") == 2


async def test_busy_models_are_asked_again(connect):
    models = FakeModels(failure(429), failure(503), answer({"number": 5}))
    assert (await ask(connect(models))).number == 5
    assert models.asked == ["main", "backup", "main"]


async def test_a_refused_request_is_not_repeated(connect):
    models = FakeModels(failure(400), failure(400))  # Such as a wrong key
    with pytest.raises(LlmUnavailable):
        await ask(connect(models))
    assert models.asked == ["main", "backup"]


async def test_the_log_says_what_failed_but_never_what_the_caller_wrote(connect, caplog):
    with pytest.raises(LlmUnavailable) as raised:
        await ask(connect(FakeModels(failure(400), answer({"number": PHONE}))))
    assert "main could not do 'test': HTTP 400" in caplog.text
    assert "backup could not do 'test': ValidationError" in caplog.text
    assert PHONE not in caplog.text + str(raised.value)


def scan(pages: int = 1) -> bytes:
    """Pages without any text inside."""
    file = BytesIO()
    with pypdfium2.PdfDocument.new() as document:
        for _ in range(pages):
            document.new_page(200, 200)
        document.save(file)
    return file.getvalue()


def text_pdf(text: str) -> bytes:
    """The smallest PDF with text inside."""
    stream = f"BT /F 12 Tf ({text}) Tj ET"
    objects = [
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1>>",
        "<</Type/Page/Parent 2 0 R/MediaBox[0 0 500 200]/Contents 4 0 R/Resources<</Font<</F 5 0 R>>>>>>",
        f"<</Length {len(stream)}>>stream\n{stream}\nendstream",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    body = "".join(f"{number} 0 obj{content}endobj\n" for number, content in enumerate(objects, start=1))
    return f"%PDF-1.4\n{body}trailer<</Size 6/Root 1 0 R>>\n%%EOF".encode()


async def test_a_document_with_text_inside_needs_no_model(connect):
    rule = "A freeze needs the id of the transfer that reached the account."
    assert await pdf_text(connect(FakeModels()), text_pdf(rule), PURPOSE) == rule


@pytest.mark.parametrize("file", [scan(pages=7), text_pdf("Scanned")])
async def test_a_scanned_document_is_copied_from_all_its_pages(connect, file):
    models = FakeModels(answer({"text": "Copied text"}))
    assert await pdf_text(connect(models), file, PURPOSE) == "Copied text"
    pictures = [part["image_url"]["url"] for part in models.material[1:]]
    assert len(pictures) == len(pypdfium2.PdfDocument(file))
    assert all(picture.startswith("data:image/jpeg;base64,") for picture in pictures)


async def test_a_callers_file_is_read_from_its_text_and_its_pages(connect):
    models = FakeModels(answer({"number": 12_000}))
    assert (
        await read_pdf(connect(models), Answer, "The amount.", text_pdf("Paid 12,000 Tk"), PURPOSE)
    ).number == 12_000
    assert "Paid 12,000 Tk" in models.material[0]["text"]
    assert len(models.material) == 2


async def test_a_very_long_file_sends_only_its_first_pages(connect):
    models = FakeModels(answer({"number": 1}))
    await read_pdf(connect(models), Answer, "The amount.", scan(pages=30), PURPOSE)
    assert len(models.material) == 1 + pdfs.MOST_PAGES


@pytest.mark.parametrize("read", [pdf_text, lambda llm, file, purpose: read_pdf(llm, Answer, "", file, purpose)])
async def test_a_broken_file_counts_as_unreadable(connect, read):
    with pytest.raises(LlmUnavailable):
        await read(connect(FakeModels()), b"not a pdf", PURPOSE)
