"""What must hold when a bank changes a rule during a run, and when we load its documents."""

import asyncio
from datetime import datetime

import httpx
import pytest

from app.llm.client import LLMError
from app.rules import documents
from app.rules.documents import load_library, save_missing_documents
from app.rules.finder import RuleBook, RuleInWords, open_rule_book
from app.rules.library import FREEZE_RULES
from app.rules.model import Evidence, FreezeRule

EVENING = datetime.fromisoformat("2027-01-01T23:10:00+06:00")
LIBRARY = {rule.document: rule for rule in FREEZE_RULES}


def document(id: str, bank: str, body: str | None = "New rule", effective: str = "2027-01-01") -> dict:
    """Without a body, it is a PDF."""
    attachment = None if body else {"id": id, "name": f"{id}.pdf", "url": f"/v1/documents/{id}/file"}
    dates = {"issued": "2027-01-01", "effective": effective}
    return {"id": id, "issuer": bank, "title": id, **dates, "replaces": None, "body": body, "attachment": attachment}


def change(bank: str, withdrawn: str, new: dict) -> dict:
    return {"run_id": "R-1", "bank": bank, "withdrawn": withdrawn, "document": new, "freezes_under_review": []}


def reading(before: str, **changes) -> dict:
    """What a model makes of a new document: the old rule with these changes."""
    return {**RuleInWords.of(LIBRARY[before]).model_dump(), **changes}


class FakeLlm:
    """Gives the prepared readings in order. Without one, no model can be reached."""

    def __init__(self, *readings: dict):
        self._readings = list(readings)
        self.material: list[str] = []
        self.may_answer = asyncio.Event()
        self.may_answer.set()

    async def ask(self, task, case, shape, instructions, content, **options):
        self.material.append(content)
        await self.may_answer.wait()
        if not self._readings:
            raise LLMError("No model is there")
        return shape.model_validate(self._readings.pop(0))


class FakeCity:
    def __init__(self, *library: dict):
        self.library = library
        self.downloads: list[str] = []

    async def documents(self) -> list[dict]:
        return list(self.library)

    async def download(self, run_id: str, url: str) -> bytes:
        self.downloads.append(url)
        return url.encode()


@pytest.fixture(autouse=True)
def pdfs_as_text(monkeypatch):
    """A fake PDF says its own address. test_llm.py covers real ones."""

    async def pdf_text(llm, file, case) -> str:
        if b"SCAN" in file:
            raise LLMError("No model is there")
        return f"Text of {file.decode()}"

    monkeypatch.setattr(documents, "pdf_text", pdf_text)


@pytest.fixture
async def open_book(db):
    async def open_book(llm: FakeLlm) -> RuleBook:
        return await open_rule_book(db, llm, FakeCity())

    return open_book


@pytest.fixture
async def runs(db) -> list[int]:
    rows = await db.fetch(
        "insert into runs (city_url, run_id) values ('city', 'R-1'), ('city', 'R-2') returning run_key"
    )
    return [row["run_key"] for row in rows]


async def rules(book: RuleBook, run_key: int, bank: str) -> dict[str, FreezeRule]:
    return {rule.document: rule for rule in await book.freeze_rules(run_key, bank, EVENING)}


async def test_a_change_counts_only_in_its_own_run(open_book, runs):
    book = await open_book(FakeLlm(reading("DW-C11", most_taka_per_request=20_000)))
    await book.change(runs[0], change("DOEL", "DW-C11", document("DW-C12", "DOEL")))
    changed = await rules(book, runs[0], "DOEL")
    assert list(changed) == ["DW-C12"]
    assert changed["DW-C12"].most_per_request == 20_000
    assert await rules(book, runs[1], "DOEL") == {"DW-C11": LIBRARY["DW-C11"]}


async def test_the_model_sees_the_old_rule_with_the_new_document(open_book, runs):
    llm = FakeLlm(reading("BC-M04", most_taka_without_approval=60_000))
    new = document("BC-M05", "BCB", "Approval is needed above 60,000 Tk.")
    await (await open_book(llm)).change(runs[0], change("BCB", "BC-M04", new))
    assert '"most_taka_without_approval": 100000' in llm.material[0]
    assert "Approval is needed above 60,000 Tk." in llm.material[0]


async def test_a_new_rule_that_comes_as_a_pdf_is_read_and_kept_for_officers(db, open_book, runs):
    llm = FakeLlm(reading("SK-M01", needs_account_check=True))
    book = await open_book(llm)
    await book.change(runs[0], change("SKY", "SK-M01", document("SK-M02", "SKY", body=None)))
    assert "Text of /v1/documents/SK-M02/file" in llm.material[0]
    assert Evidence.ACCOUNT_CHECK in (await rules(book, runs[0], "SKY"))["SK-M02"].evidence
    saved = await db.fetchrow("select run_key, body from documents where document_id = 'SK-M02'")
    assert tuple(saved) == (runs[0], "Text of /v1/documents/SK-M02/file")


async def test_a_rule_can_change_twice_in_one_run(open_book, runs):
    first = reading("NB-C14", temporary_freeze_lasts_minutes=20)
    book = await open_book(FakeLlm(first, {**first, "needs_account_check": True}))
    await book.change(runs[0], change("NEON", "NB-C14", document("NB-C17", "NEON")))
    await book.change(runs[0], change("NEON", "NB-C17", document("NB-C18", "NEON")))
    now = await rules(book, runs[0], "NEON")
    assert set(now) == {"NB-M03", "NB-C18"}
    assert now["NB-C18"].lasts_minutes == 20
    assert Evidence.ACCOUNT_CHECK in now["NB-C18"].evidence


async def test_a_bank_can_end_one_way_of_freezing(open_book, runs):
    book = await open_book(FakeLlm(reading("NB-C14", allows_freezes=False)))
    await book.change(runs[0], change("NEON", "NB-C14", document("NB-C17", "NEON")))
    assert await rules(book, runs[0], "NEON") == {"NB-M03": LIBRARY["NB-M03"]}


@pytest.mark.parametrize("opens", ["22:00", "22:00:00+06:00", "22:00:00Z"])
async def test_new_night_hours_leave_the_basis_as_it_was(open_book, runs, opens):
    book = await open_book(FakeLlm(reading("OH-M05", night_desk_opens=opens)))
    await book.change(runs[0], change("OHB", "OH-C07", document("OH-C09", "OHB")))
    now = await rules(book, runs[0], "OHB")
    assert list(now) == ["OH-M05"]
    assert now["OH-M05"].channel_at(EVENING) == "NIGHT"
    assert (await rules(book, runs[1], "OHB"))["OH-M05"].channel_at(EVENING) is None


async def test_a_document_without_a_freeze_rule_changes_none(open_book, runs):
    llm = FakeLlm()
    book = await open_book(llm)
    await book.change(runs[0], change("NEON", "NB-C16", document("NB-C17", "NEON")))
    assert set(await rules(book, runs[0], "NEON")) == {"NB-M03", "NB-C14"}
    assert llm.material == []


async def test_a_rule_has_no_force_before_its_day(open_book, runs):
    book = await open_book(FakeLlm(reading("DW-C11")))
    await book.change(runs[0], change("DOEL", "DW-C11", document("DW-C12", "DOEL", effective="2027-01-05")))
    assert await rules(book, runs[0], "DOEL") == {}


@pytest.mark.parametrize("new", [document("BC-M05", "BCB"), document("BC-SCAN", "BCB", body=None)])
async def test_when_no_model_can_read_the_change_we_send_more_proof(open_book, runs, new):
    book = await open_book(FakeLlm())
    await book.change(runs[0], change("BCB", "BC-M04", new))
    rule = (await rules(book, runs[0], "BCB"))[new["id"]]
    assert rule.evidence >= {Evidence.TRACE, Evidence.ACCOUNT_CHECK, Evidence.STATEMENT}
    assert Evidence.APPROVAL in rule.evidence_for(130_000)


async def test_the_same_event_twice_changes_the_rule_once(open_book, runs):
    llm = FakeLlm(reading("DW-C11", most_taka_per_request=20_000))
    book = await open_book(llm)
    for _ in range(2):
        await book.change(runs[0], change("DOEL", "DW-C11", document("DW-C12", "DOEL")))
    assert (await rules(book, runs[0], "DOEL"))["DW-C12"].most_per_request == 20_000
    assert len(llm.material) == 1


async def test_a_case_waits_while_its_bank_changes_the_rule(open_book, runs):
    llm = FakeLlm(reading("DW-C11", most_taka_per_request=20_000))
    llm.may_answer.clear()
    book = await open_book(llm)
    changing = asyncio.create_task(book.change(runs[0], change("DOEL", "DW-C11", document("DW-C12", "DOEL"))))
    while not llm.material:
        await asyncio.sleep(0.01)
    asked = asyncio.create_task(rules(book, runs[0], "DOEL"))
    assert set(await rules(book, runs[0], "BCB")) == {"BC-M04"}  # Other banks go on
    answered, _ = await asyncio.wait({asked}, timeout=0.3)
    assert not answered
    llm.may_answer.set()
    await changing
    assert list(await asked) == ["DW-C12"]


async def test_a_release_names_the_manual_that_took_over(open_book, runs):
    book = await open_book(FakeLlm(reading("OH-M05")))
    await book.change(runs[0], change("OHB", "OH-M05", document("OH-M12", "OHB")))
    assert (await book.release_rule(runs[0], "OHB", EVENING)).document == "OH-M12"
    assert (await book.release_rule(runs[1], "OHB", EVENING)).document == "OH-M05"


@pytest.mark.parametrize(
    ("opens", "closes", "channel"), [("23:30", "06:00", None), ("23:00", "06:00", "NIGHT"), ("00:00", "06:00", None)]
)
def test_the_night_desk_keeps_its_hours(opens, closes, channel):
    hours = {"night_desk_opens": opens, "night_desk_closes": closes}
    assert FreezeRule.model_validate({**dict(LIBRARY["OH-M05"]), **hours}).channel_at(EVENING) == channel


async def test_the_library_is_loaded_once(db, open_book):
    await open_book(FakeLlm())
    city = FakeCity(document("BC-M04", "BCB", body=None), document("CN-01", "CITY", "Which rule applies"))
    for _ in range(2):
        await save_missing_documents(db, city, FakeLlm())
    rows = await db.fetch("select run_key, document_id, body from documents order by document_id")
    assert [tuple(row) for row in rows] == [
        (None, "BC-M04", "Text of /v1/documents/BC-M04/file"),
        (None, "CN-01", "Which rule applies"),
    ]
    assert len(city.downloads) == 1


async def test_a_scan_that_no_model_can_read_does_not_stop_the_others(db, open_book):
    await open_book(FakeLlm())
    city = FakeCity(document("SCAN", "BCB", body=None), document("CN-01", "CITY"))
    await save_missing_documents(db, city, FakeLlm())
    assert await db.fetchval("select array_agg(document_id) from documents") == ["CN-01"]


async def test_the_library_is_loaded_as_soon_as_the_city_answers(db, open_book, monkeypatch):
    monkeypatch.setattr(documents, "TRY_AGAIN_AFTER", 0)
    await open_book(FakeLlm())

    class SleepyCity(FakeCity):
        calls = 0

        async def documents(self) -> list[dict]:
            self.calls += 1
            if self.calls < 3:
                raise httpx.ConnectError("refused")
            return await super().documents()

    await load_library(db, SleepyCity(document("CN-01", "CITY")), FakeLlm())
    assert await db.fetchval("select count(*) from documents") == 1
