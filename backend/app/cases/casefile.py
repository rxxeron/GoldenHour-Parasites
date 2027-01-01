"""One open case: its requests, its answers and its record.

A case is worked by an ordinary function. Every request has a name, and its result is saved under that name. After a
restart the function simply runs again: requests that were already made return their saved result.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import asyncpg

from app.cases.tracing import Movement
from app.engine import store
from app.engine.city import City, CityError
from app.engine.clock import Clock
from app.engine.ledger import Ledger, Transfer
from app.engine.signals import Signals
from app.engine.store import RunningRun
from app.llm.advisor import Advisor
from app.llm.client import LLM
from app.llm.costs import CaseRef
from app.llm.messages import MessageFacts
from app.records import add_step
from app.rules.finder import RuleBook

logger = logging.getLogger(__name__)

CLOSE_BEFORE_END = timedelta(minutes=2)
LOOK_AGAIN = 2  # City minutes between looks when nothing happens


@dataclass(frozen=True)
class Tools:
    """What every case works with."""

    db: asyncpg.Pool
    city: City
    llm: LLM
    advisor: Advisor
    clock: Clock
    signals: Signals
    rules: RuleBook


@dataclass(frozen=True)
class Caller:
    message_id: str
    customer_id: str
    customer_name: str
    bank: str
    accounts: tuple[str, ...]
    body: str
    transfer_ref: str | None
    files: tuple[dict, ...]
    facts: MessageFacts


@dataclass(frozen=True)
class Answer:
    evidence_id: str
    text: str
    files: tuple[dict, ...]


@dataclass(frozen=True)
class HeldMoney:
    """A freeze that one of our requests made."""

    freeze_id: str
    account_id: str
    bank: str
    amount: int
    kind: str
    status: str
    basis: str  # The document that allows it
    since: datetime
    renewed_at: datetime


class CaseFile:
    def __init__(self, tools: Tools, run: RunningRun, case_key: int, case_id: str):
        self.tools = tools
        self.run = run
        self.key = case_key
        self.id = case_id
        self.ledger = Ledger(tools.city, run.run_id)

    @property
    def now(self) -> datetime:
        return self.tools.clock.now(self.run.run_key)

    @property
    def minutes_left(self) -> float:
        """City minutes until the case must be closed."""
        return (self.run.ends_at - CLOSE_BEFORE_END - self.now) / timedelta(minutes=1)

    @property
    def ref(self) -> CaseRef:
        """So that an LLM call counts towards this case."""
        return CaseRef(self.run.run_key, self.key)

    async def callers(self) -> list[Caller]:
        """Everyone who wrote about this matter, first one first."""
        rows = await self.tools.db.fetch(
            """select message_id, customer_id, customer_name, bank, accounts, body, transfer_ref, files, understood
               from messages where case_key = $1 order by at, message_id""",
            self.key,
        )
        return [
            Caller(
                message_id=row["message_id"],
                customer_id=row["customer_id"],
                customer_name=row["customer_name"],
                bank=row["bank"],
                accounts=tuple(row["accounts"]),
                body=row["body"],
                transfer_ref=row["transfer_ref"],
                files=tuple(row["files"]),
                facts=MessageFacts.model_validate(row["understood"]),
            )
            for row in rows
        ]

    async def something_new(self, minutes: float) -> None:
        """Until something happens in the city, or the time is up."""
        seconds = self.tools.clock.real_seconds(self.run.run_key, min(minutes, self.minutes_left))
        await self.tools.signals.wait(self.run.run_key, max(seconds, 0.2))

    async def sleep(self, minutes: float) -> None:
        await asyncio.sleep(self.tools.clock.real_seconds(self.run.run_key, minutes))

    async def sent_request(self, name: str) -> dict | None:
        """The request we already made under this name, perhaps before a restart."""
        return await self.tools.db.fetchval(
            "select request from actions where case_key = $1 and name = $2", self.key, name
        )

    async def next_name(self, request: str) -> str:
        """A new name for a request that we repeat on purpose, such as a renewal."""
        pending = await self.tools.db.fetchval(
            """select name from actions
               where case_key = $1 and starts_with(name, $2) and result is null
               order by name desc limit 1""",
            self.key,
            f"{request} #",
        )
        if pending:
            return pending
        made = await self.tools.db.fetchval(
            "select count(*) from actions where case_key = $1 and starts_with(name, $2)", self.key, f"{request} #"
        )
        return f"{request} #{made + 1}"

    # Requests

    async def act(self, name: str, request: dict) -> dict:
        """Make a request once, and wait for its result."""
        db = self.tools.db
        saved = await db.fetchrow("select * from actions where case_key = $1 and name = $2", self.key, name)
        if saved and saved["result"]:
            return saved["result"]
        if saved and saved["action_id"]:
            result = await self._result_of(saved["action_id"], saved["ready_at"])
        else:
            request = saved["request"] if saved else request
            await db.execute(
                "insert into actions (case_key, name, request) values ($1, $2, $3) on conflict do nothing",
                self.key,
                name,
                request,
            )
            result = await self._send(name, request)
        await db.execute("update actions set result = $3 where case_key = $1 and name = $2", self.key, name, result)
        return result

    async def _send(self, name: str, request: dict) -> dict:
        key = f"{self.run.run_key}-{self.id}-{name}"
        attempt = 0
        while True:
            attempt += 1
            try:
                started = await self.tools.city.start_action(self.run.run_id, self.id, request, key)
            except CityError as error:
                if error.code not in ("BANK_TIMEOUT", "BANK_UNAVAILABLE") or self.minutes_left <= 0:
                    raise
                await self.note("BANK_DOWN", f"{error.code} for: {name}", reason="Trying again")
                if error.code == "BANK_TIMEOUT" and request["type"] == "REQUEST_FREEZE":
                    if result := await self._find_lost_freeze_request(f"{name}, check {attempt}", request):
                        return result
                await asyncio.sleep(self.tools.clock.real_seconds(self.run.run_key, 1))
                continue
            ready_at = datetime.fromisoformat(started["ready_at"])
            await self.tools.db.execute(
                "update actions set action_id = $3, ready_at = $4 where case_key = $1 and name = $2",
                self.key,
                name,
                started["action_id"],
                ready_at,
            )
            return await self._result_of(started["action_id"], ready_at)

    async def _result_of(self, action_id: str, ready_at: datetime) -> dict:
        event = await self._event("ACTION_RESULT", {"action_id": action_id}, ready_at + timedelta(minutes=1))
        if event:
            return event["result"]
        deadline = min(ready_at + timedelta(minutes=15), self.run.ends_at - timedelta(seconds=30))
        for _ in range(40):
            action = await self.tools.city.action(self.run.run_id, action_id)
            if action["result"] is not None:
                return action["result"]
            if self.now >= deadline:
                break
            await asyncio.sleep(self.tools.clock.real_seconds(self.run.run_key, 0.5))
        raise TimeoutError(f"Action {action_id} did not return a result before deadline")

    async def _find_lost_freeze_request(self, name: str, request: dict) -> dict | None:
        """After a timeout, ask which freeze requests the banks received, so that we never freeze money twice."""
        known_ids = {money.freeze_id for money in await self.held_money()}
        for look in range(10):
            listed = await self.act(f"{name}.{look}", {"type": "LIST_REQUESTS"})
            found = [
                sent
                for sent in listed["requests"]
                if sent["account_id"] == request["account_id"]
                and sent["amount"] == request["amount"]
                and sent.get("freeze_id") not in known_ids
            ]
            if not found:
                return None
            if found[-1]["status"] != "PENDING":
                return found[-1]
            await asyncio.sleep(self.tools.clock.real_seconds(self.run.run_key, 0.5))
        return None

    async def _event(self, kind: str, fields: dict, until: datetime) -> dict | None:
        clock, run_key = self.tools.clock, self.run.run_key
        return await self.tools.signals.wait_for(
            run_key,
            lambda: store.find_event(self.tools.db, run_key, kind, fields),
            clock.real_seconds_until(run_key, until),
        )

    async def ask(self, info: str, message_id: str) -> Answer | None:
        """Ask a caller for one thing. Waits for a late answer until the case must close."""
        about = {"info": info, "message_id": message_id}
        result = await self.act(f"ask {info} of {message_id}", {"type": "ASK_CALLER", **about})
        if result["status"] == "LATER":
            await self.note("ANSWER", f"Asked for {info}. The caller will send it later")
            result = await self._event("CALLER_UPDATE", about, self.run.ends_at - CLOSE_BEFORE_END) or {}
        if "evidence_id" not in result:
            await self.note("ANSWER", f"Asked for {info}. The caller has no answer")
            return None
        files = tuple(result.get("attachments") or ())
        names = ", ".join(file["id"] for file in files)
        await self.note(
            "ANSWER",
            f"Asked for {info}",
            result=result["text"] or f"File {names}",
            evidence=[result["evidence_id"]],
        )
        return Answer(result["evidence_id"], result["text"], files)

    # Records

    async def note(self, kind: str, summary: str, **details) -> None:
        await add_step(
            self.tools.db,
            run_key=self.run.run_key,
            case_key=self.key,
            at=self.now,
            kind=kind,
            summary=summary,
            **details,
        )

    async def save_theft(self, stolen: Sequence[Transfer]) -> None:
        await self.tools.db.execute(
            "update cases set stolen_refs = $2, stolen_amount = $3 where case_key = $1",
            self.key,
            [theft.ref for theft in stolen],
            sum(theft.amount for theft in stolen),
        )

    async def save_movements(self, movements: list[Movement]) -> None:
        await self.tools.db.executemany(
            """insert into movements (case_key, ref, at, amount, from_account, to_account, to_bank)
               values ($1, $2, $3, $4, $5, $6, $7)
               on conflict (case_key, ref) do update set amount = excluded.amount""",
            [
                (self.key, move.ref, move.at, move.amount, move.from_account, move.to_account, move.to_bank)
                for move in movements
            ],
        )

    async def save_freeze(self, held: HeldMoney) -> None:
        await self.tools.db.execute(
            """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis, since,
                                    renewed_at)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
               on conflict (run_key, freeze_id) do update
               set amount = excluded.amount, kind = excluded.kind, status = excluded.status, basis = excluded.basis,
                   renewed_at = excluded.renewed_at""",
            self.run.run_key,
            held.freeze_id,
            self.key,
            held.bank,
            held.account_id,
            held.amount,
            held.kind,
            held.status,
            held.basis,
            held.since,
            held.renewed_at,
        )

    async def held_money(self) -> list[HeldMoney]:
        """This case's freezes that still hold money."""
        rows = await self.tools.db.fetch(
            """select freeze_id, account_id, bank, amount, kind, status, basis, since, renewed_at from freezes
               where case_key = $1 and status in ('ACTIVE', 'UNDER_REVIEW')""",
            self.key,
        )
        return [HeldMoney(**row) for row in rows]

    async def close(
        self, outcome: str, to_caller: str, to_bank: str, evidence: list[str], unsure: str | None = None
    ) -> None:
        closing = {
            "outcome": outcome,
            "message_to_caller": to_caller,
            "report_to_bank": to_bank,
            "evidence": evidence,
        }
        try:
            await self.tools.city.close_case(self.run.run_id, self.id, closing)
        except CityError as error:
            if error.code != "CASE_CLOSED":  # We closed it before a restart
                raise
        await self.note(
            "CLOSE",
            f"Closed as {outcome}",
            result=to_caller,
            reason=to_bank,
            evidence=evidence,
            unsure=unsure,
        )
        await self.tools.db.execute(
            """update cases set outcome = $2, message_to_caller = $3, report_to_bank = $4, unsure = $5, closed_at = $6
               where case_key = $1""",
            self.key,
            outcome,
            to_caller,
            to_bank,
            unsure,
            self.now,
        )
