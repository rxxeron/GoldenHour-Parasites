"""Officers can open what a decision rests on, but never what belongs to another bank's customer."""

from datetime import datetime

import pytest

from app.engine.city import CityError
from app.portal.evidence import EvidenceRoom, OnlyForTheHomeBank, case_files
from app.portal.setup import prepare_portal

CITY = "http://city.test"
AT = datetime.fromisoformat("2027-01-01T23:10:00+06:00")
PDF = b"%PDF-1.7 a report"
REPORT = {"id": "F-2", "url": "/v1/runs/R-1/files/F-2", "name": "gd-copy.pdf", "content_type": "application/pdf"}


class FakeCity:
    def __init__(self):
        self.asked: list[str] = []

    async def transfer(self, _run_id: str, ref: str) -> dict:
        self.asked.append(ref)
        if ref == "TX-9":
            raise CityError(404, "TRANSFER_NOT_FOUND", "No such transfer.")
        return {
            "ref": ref, "at": AT.isoformat(), "amount": 50000, "memo": "rent",
            "from_account": "BC-1", "from_bank": "BCB", "to_account": "NB-2", "to_bank": "NEON",
        }  # fmt: skip

    async def download(self, _run_id: str, url: str) -> bytes:
        self.asked.append(url)
        return PDF


@pytest.fixture
async def case_key(db) -> int:
    """A theft at BCB with money frozen at NEON. The caller sent a police report with a late answer."""
    await prepare_portal(db)
    run_key = await db.fetchval("insert into runs (city_url, run_id) values ($1, 'R-1') returning run_key", CITY)
    key = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, opened_at, closed_at)
           values ($1, 'K-1', 'BCB', 'C-1', 'THEFT', $2, $2) returning case_key""",
        run_key,
        AT,
    )
    await db.execute(
        """insert into steps (run_key, case_key, at, kind, summary, evidence)
           values ($1, $2, $3, 'DECISION', 'Froze it', '{TX-1,TX-9,ST-4,F-2,BC-1}')""",
        run_key,
        key,
        AT,
    )
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis, since,
                                renewed_at)
           values ($1, 'FZ-1', $2, 'NEON', 'NB-2', 50000, 'PERMANENT', 'ACTIVE', 'NB-M03', $3, $3)""",
        run_key,
        key,
        AT,
    )
    answer = {"evidence_id": "ST-4", "info": "POLICE_REPORT", "text": "It went to NB-2", "attachments": [REPORT]}
    await db.execute(
        "insert into events (run_key, n, kind, at, payload) values ($1, 1, 'CALLER_UPDATE', $2, $3)",
        run_key,
        AT,
        answer,
    )
    return key


async def test_the_victims_bank_can_open_everything(db, case_key):
    room = EvidenceRoom(db, FakeCity(), CITY)
    transfer = await room.open(case_key, "TX-1", "BCB")
    assert dict(transfer.facts) == {
        "Amount": "50,000 Tk", "From": "BC-1 at Byte City Bank", "To": "an account at Neon Bank", "Note": "rent"
    }  # fmt: skip
    answer = await room.open(case_key, "ST-4", "BCB")
    assert answer.text == "It went to an account at Neon Bank"
    assert answer.facts == [("We asked for", "police report")]
    assert [file.id for file in answer.files] == ["F-2"] == [file.id for file in await case_files(db, case_key)]
    assert await room.file(case_key, "F-2", "BCB") == PDF


async def test_the_bank_that_froze_money_sees_the_transfer_but_not_the_customers_words(db, case_key):
    room = EvidenceRoom(db, FakeCity(), CITY)
    transfer = await room.open(case_key, "TX-1", "NEON")
    assert dict(transfer.facts)["From"] == "an account at Byte City Bank"
    for private in (room.open(case_key, "ST-4", "NEON"), room.file(case_key, "F-2", "NEON")):
        with pytest.raises(OnlyForTheHomeBank):
            await private


async def test_a_bank_without_a_part_in_the_case_gets_nothing(db, case_key):
    room = EvidenceRoom(db, FakeCity(), CITY)
    assert await room.open(case_key, "TX-1", "SKY") is None
    assert await room.file(case_key, "F-2", "SKY") is None


async def test_evidence_of_another_case_cannot_be_opened(db, case_key):
    city = FakeCity()
    room = EvidenceRoom(db, city, CITY)
    assert await room.open(case_key, "TX-777", "BCB") is None
    assert await room.file(case_key, "F-777", "BCB") is None
    assert city.asked == []


async def test_copies_stay_when_the_city_is_gone(db, case_key):
    city = FakeCity()
    room = EvidenceRoom(db, city, CITY)
    await room.keep_new_ones()
    await room.keep_new_ones()  # Nothing is fetched twice, not even what the city doesn't have
    assert sorted(city.asked) == ["/v1/runs/R-1/files/F-2", "TX-1", "TX-9"]
    later = EvidenceRoom(db, FakeCity(), "http://evaluator.test")
    assert await later.file(case_key, "F-2", None) == PDF
    assert dict((await later.open(case_key, "TX-1", None)).facts)["To"] == "NB-2 at Neon Bank"
    assert await later.open(case_key, "TX-9", None) is None
