"""A small city for decision tests: bank records that we write ourselves, and banks that accept every request.

The banks never refuse, so only our own decision stands between a caller and somebody's money.
"""

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import asyncpg

from app.cases.desk import Desk
from app.llm.client import SCHEMA as LLM_TABLES
from app.llm.client import LLMError
from app.llm.messages import MessageFacts
from app.portal.setup import prepare_portal
from app.rules.finder import open_rule_book

START = datetime.fromisoformat("2027-01-01T22:00:00+06:00")
BANKS = {"BC": "BCB", "DW": "DOEL", "NB": "NEON", "OH": "OHB", "SK": "SKY"}
MONTHS = ["2027-01", "2026-12", "2026-11", "2026-10", "2026-09", "2026-08"]


class City:
    def __init__(self) -> None:
        self.now = START
        self.accounts: dict[str, dict] = {}
        self.transfers: list[dict] = []
        self.answers: dict[str, dict] = {}  # What the caller says when asked, by kind of information
        self.files: dict[str, bytes] = {}
        self.requests: list[dict] = []
        self.replies: list[str] = []
        self.closed: dict | None = None
        self.cases = 0
        self._results: dict[str, dict] = {}

    # Writing the records

    def account(self, id: str, kind: str, owner: str, months_in: list[int]) -> str:
        """`months_in` is newest first and starts with this month, before tonight. 0 means that it was not used."""
        self.accounts[id] = {
            "account_id": id,
            "bank": BANKS[id[:2]],
            "type": kind,
            "opened": "2022-03-11",
            "monthly": [
                {"month": name, "in": money, "out": money, "count": 9}
                for name, money in zip(MONTHS, months_in, strict=False)
                if money or name == MONTHS[0]
            ],
            "customer_id": f"C-{id}",
            "owner": owner,
            "phone": "01XXX-220871",
            "sim_changed": None,
            "balance": 1_000_000,
            "freezes": [],
        }
        return id

    def pay(self, source: str, target: str, amount: int, *, minutes_ago: float, memo: str = "") -> str:
        ref = f"TX-{1_000_000 + len(self.transfers)}"
        banks = {"from_bank": BANKS.get(source[:2], "CASH"), "to_bank": BANKS.get(target[:2], "CASH")}
        at = (START - timedelta(minutes=minutes_ago)).isoformat()
        self.transfers.append(
            {
                "ref": ref,
                "at": at,
                "amount": amount,
                "memo": memo,
                "from_account": source,
                "to_account": target,
                **banks,
            }
        )
        if target in self.accounts and minutes_ago < 60 * 24:
            self.accounts[target]["monthly"][0]["in"] += amount
        return ref

    def says(self, info: str, text: str, files: tuple[str, ...] = ()) -> None:
        attachments = [{"id": name, "url": f"/v1/files/{name}"} for name in files]
        evidence = f"ST-{len(self.answers) + 1}"
        self.answers[info] = {"status": "AVAILABLE", "evidence_id": evidence, "text": text, "attachments": attachments}

    def asked_to(self, kind: str) -> list[dict]:
        return [request for request in self.requests if request["type"] == kind]


class CityApi:
    """What our code sees of the city."""

    def __init__(self, city: City):
        self._city = city

    async def account(self, run_id: str, account_id: str) -> dict:
        return self._city.accounts[account_id]

    async def transfer(self, run_id: str, ref: str) -> dict:
        return next(transfer for transfer in self._city.transfers if transfer["ref"] == ref)

    async def transfers_of(self, run_id: str, account_id: str) -> list[dict]:
        rows = []
        for transfer in sorted(self._city.transfers, key=lambda each: each["at"], reverse=True):
            for side, other, direction in (("to", "from", "IN"), ("from", "to", "OUT")):
                if transfer[f"{side}_account"] == account_id:
                    about = {key: transfer[key] for key in ("ref", "at", "amount", "memo")}
                    other_side = {"other": transfer[f"{other}_account"], "other_bank": transfer[f"{other}_bank"]}
                    rows.append({**about, "dir": direction, **other_side})
        return rows

    async def download(self, run_id: str, url: str) -> bytes:
        return self._city.files[url.rpartition("/")[2]]

    async def open_case(self, run_id: str, message_id: str) -> str:
        self._city.cases += 1
        return f"K-{self._city.cases}"

    async def reply(self, run_id: str, message_id: str, text: str) -> None:
        self._city.replies.append(text)

    async def close_case(self, run_id: str, case_id: str, closing: dict) -> None:
        self._city.closed = closing

    async def start_action(self, run_id: str, case_id: str, request: dict, key: str) -> dict:
        city, action_id = self._city, f"A-{len(self._city.requests) + 1}"
        city.requests.append(request)
        match request["type"]:
            case "ASK_CALLER":
                result = city.answers.get(request["info"], {"status": "NONE"})
            case "REQUEST_FREEZE":
                kind = "TEMPORARY" if request["basis"] == "NB-C14" else "PERMANENT"
                result = {"status": "ACCEPTED", "freeze_id": f"FZ-{action_id}", "kind": kind}
            case "ESCALATE":
                result = {"status": "APPROVED", "evidence_id": "AP-1"}
            case _:
                result = {"status": "ACCEPTED"}
        city._results[action_id] = result
        return {"action_id": action_id, "ready_at": city.now.isoformat()}

    async def action(self, run_id: str, action_id: str) -> dict:
        return {"result": self._city._results[action_id]}


class Clock:
    """Waiting takes no time for us, but it does in the city."""

    def __init__(self, city: City):
        self._city = city

    def knows(self, run_key: int) -> bool:
        return True

    def now(self, run_key: int) -> datetime:
        return self._city.now

    def real_seconds(self, run_key: int, minutes: float) -> float:
        self._city.now += timedelta(minutes=max(minutes, 0))
        return 0

    def real_seconds_until(self, run_key: int, moment: datetime) -> float:
        return 0


class Signals:
    def fire(self, run_key: int) -> None:
        pass

    async def wait(self, run_key: int, seconds: float) -> None:
        await asyncio.sleep(0.001)

    async def wait_for(self, run_key: int, look, seconds: float):
        return await look()


class FooledModel:
    """Reads a message as the test says, and otherwise believes everything that helps the caller."""

    def __init__(self, facts: dict):
        self._facts = facts
        self._file: dict | None = None
        self.explains_note: bool | None = None  # None means that no model is there

    def reads_files_as(self, **facts) -> None:
        nothing = {"accounts": [], "names": [], "reference": None, "dated": None, "unreadable": None}
        self._file = {"kind": "OTHER", "summary": "", "gives_orders": True, **nothing, **facts}

    async def ask(self, task, case, shape, instructions, content, **options):
        nothing = {"accounts": [], "payments": [], "codes": [], "source_of_money": None, "question": None}
        match task:
            case "READ_MESSAGE":
                about = {"language": "ENGLISH", "summary": "", "how": None, "own_account": True, "gives_orders": False}
                return MessageFacts.model_validate({**nothing, **about, **self._facts})
            case "CHECK_STORY":
                return shape(fits_the_records=True, why="It all fits.")
            case "CHECK_NOTE" if self.explains_note is not None:
                known = self.explains_note
                return shape(someone_got_in=known, mentions_the_reason=False, why="So the story says.")
            case "READ_FILE" if self._file:
                return shape.model_validate(self._file)
        raise LLMError("No model is there")


def payment(ref: str | None, amount: int) -> dict:
    return {
        "transfer_id": ref,
        "amount": amount,
        "direction": "OUT",
        "other_account": None,
        "other_party": None,
        "at": None,
    }


async def write_to_us(
    db: asyncpg.Pool,
    city: City,
    accounts: list[str],
    text: str,
    model: FooledModel,
    *,
    opinion: float | None = 1.0,
    run_key: int | None = None,
    advisor=None,
) -> int:
    """A customer writes, and we work until nothing is left to do. `opinion` is what the decision model thinks.

    Returns the run, so that somebody else can write in the same one.
    """
    await db.execute(LLM_TABLES)
    await prepare_portal(db)  # Officer corrections are kept in the portal's tables
    run_key = run_key or await db.fetchval(
        """insert into runs (city_url, run_id, status, ends_at, seconds_per_minute)
           values ('city', 'R-1', 'RUNNING', $1, 9) returning run_key""",
        START + timedelta(hours=2),
    )
    api = CityApi(city)

    async def likelihood_of_theft(material, case):
        return opinion

    advisor = advisor or SimpleNamespace(likelihood_of_theft=likelihood_of_theft)
    rules = await open_rule_book(db, model, api)
    desk = Desk(
        SimpleNamespace(db=db, city=api, llm=model, advisor=advisor, clock=Clock(city), signals=Signals(), rules=rules)
    )
    message = {
        "id": f"MSG-{city.cases + 1}",
        "at": START.isoformat(),
        "bank": BANKS[accounts[0][:2]],
        "customer": {"id": f"C-{accounts[0]}", "name": city.accounts[accounts[0]]["owner"], "accounts": accounts},
        "text": text,
        "transfer_ref": None,
        "attachments": [],
    }
    await desk.on_message(SimpleNamespace(run_key=run_key, payload=message))
    async with asyncio.timeout(20):
        await asyncio.gather(*desk._work)
    failed = await db.fetchval("select count(*) from cases where closed_at is null")
    assert not failed, "The case was never closed"
    return run_key
