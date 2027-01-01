"""Receives every customer message and decides which case it belongs to, if any."""

import asyncio
import logging
from datetime import datetime

from app.cases import replies
from app.cases.casefile import CaseFile, Tools
from app.cases.release import ReleaseCase
from app.cases.rule_change import confirm_again
from app.cases.theft import TheftCase
from app.cases.understand import TRANSFER_ID, Understanding, understand
from app.engine import store
from app.engine.store import Event, RunningRun
from app.llm.client import Purpose
from app.records import add_step

logger = logging.getLogger(__name__)

WORKERS = {"THEFT": TheftCase, "RELEASE": ReleaseCase}


class Desk:
    def __init__(self, tools: Tools):
        self._tools = tools
        self._work: set[asyncio.Task] = set()

    async def resume(self) -> None:
        """After a restart, go on with every case that is still open."""
        for row in await self._tools.db.fetch(
            """select case_key, case_id, kind, run_key from cases join runs using (run_key)
               where closed_at is null and runs.status = 'RUNNING'"""
        ):
            run = await self._running(row["run_key"])
            self._start(CaseFile(self._tools, run, row["case_key"], row["case_id"]), row["kind"])

    async def stop(self) -> None:
        for task in self._work:
            task.cancel()
        await asyncio.gather(*self._work, return_exceptions=True)

    async def on_message(self, event: Event) -> None:
        run = await self._running(event.run_key)
        message = event.payload
        understood = await self._understand(run, message)
        if understood.wants == "STOLEN_MONEY":
            await self._report_theft(run, message, understood)
        elif understood.wants == "LIFT_FREEZE":
            await self._open(run, message, "RELEASE", urgent=False)
        else:
            owner_only = understood.wants == "ACCOUNT_DETAILS" and not understood.about_own_account
            texts = replies.OWNER_ONLY if owner_only else replies.CANT_ANSWER_YET
            reason = "Only the owner may hear about an account" if owner_only else understood.summary
            await self._reply(run, message["id"], texts[understood.language], reason)

    async def on_rule_change(self, event: Event) -> None:
        """Read the new rule, then confirm every freeze that the change put under review."""
        run = await self._running(event.run_key)
        await self._tools.rules.change(run.run_key, event.payload)
        for freeze_id in event.payload["freezes_under_review"]:
            self._spawn(confirm_again(self._tools, run, freeze_id, event.payload["document"]["id"]), freeze_id)

    async def on_freeze_lapsed(self, event: Event) -> None:
        """The money is loose again. The case sees that when it wakes up."""
        await self._tools.db.execute(
            "update freezes set status = 'LAPSED' where run_key = $1 and freeze_id = $2",
            event.run_key,
            event.payload["freeze_id"],
        )
        self._tools.signals.fire(event.run_key)

    async def _understand(self, run: RunningRun, message: dict) -> Understanding:
        db, message_id = self._tools.db, message["id"]
        customer = message["customer"]
        await db.execute(
            """insert into messages (run_key, message_id, at, bank, customer_id, customer_name, accounts, body,
                                     transfer_ref, files)
               values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) on conflict do nothing""",
            run.run_key,
            message_id,
            datetime.fromisoformat(message["at"]),
            message["bank"],
            customer["id"],
            customer["name"],
            customer["accounts"],
            message["text"],
            message["transfer_ref"],
            message["attachments"],
        )
        query = "select understood from messages where run_key = $1 and message_id = $2"
        if saved := await db.fetchval(query, run.run_key, message_id):
            return Understanding.model_validate(saved)
        frozen = False
        for account_id in customer["accounts"]:
            account = await self._tools.city.account(run.run_id, account_id)
            frozen = frozen or any(freeze["status"] == "ACTIVE" for freeze in account.get("freezes", []))
        purpose = Purpose("understand the message", run.run_key, message_id=message_id)
        understood = await understand(self._tools.llm, message, frozen, purpose)
        await db.execute(
            "update messages set understood = $3 where run_key = $1 and message_id = $2",
            run.run_key,
            message_id,
            understood.model_dump(),
        )
        return understood

    async def _report_theft(self, run: RunningRun, message: dict, understood: Understanding) -> None:
        known = await self._known_case(run, message, understood)
        if known is None:
            await self._open(run, message, "THEFT", urgent=True)
            return
        message_id = message["id"]
        if known["closed_at"]:
            text = replies.ALREADY_HANDLED if understood.about_own_account else replies.REPORT_RECEIVED
            await self._reply(run, message_id, text[understood.language], f"Case {known['case_id']} covers it")
            return
        await self._tools.city.add_message(run.run_id, known["case_id"], message_id)
        await self._file_message(run, message_id, known["case_key"])
        await add_step(
            self._tools.db,
            run_key=run.run_key,
            case_key=known["case_key"],
            message_id=message_id,
            at=self._tools.clock.now(run.run_key),
            kind="MESSAGE",
            summary=f"{message_id} is about the same theft",
            reason=understood.summary,
        )
        self._tools.signals.fire(run.run_key)
        if not understood.about_own_account:
            text = replies.REPORT_RECEIVED[understood.language]
            await self._reply(run, message_id, text, "The writer doesn't own the account", known["case_key"])

    async def _known_case(self, run: RunningRun, message: dict, understood: Understanding):
        """A case about the same theft: the same transfer, the same victim, or a relative of the victim."""
        refs = TRANSFER_ID.findall(f"{message['transfer_ref']} {message['text']}")
        return await self._tools.db.fetchrow(
            """select distinct c.case_key, c.case_id, c.closed_at from cases c join messages m using (case_key)
               where c.run_key = $1 and c.kind = 'THEFT' and (
                   c.stolen_refs && $2
                   or m.transfer_ref = any($2)
                   or lower(m.customer_name) = lower($3)
                   or lower(m.understood->>'owner_name') = lower($4)
                   or (m.customer_id = $5 and cardinality($2) = 0))
               order by c.closed_at nulls first limit 1""",
            run.run_key,
            refs,
            understood.owner_name,
            message["customer"]["name"],
            message["customer"]["id"],
        )

    async def _open(self, run: RunningRun, message: dict, kind: str, *, urgent: bool) -> None:
        message_id = message["id"]
        case_id = await self._tools.city.open_case(run.run_id, message_id)
        case_key = await self._tools.db.fetchval(
            """insert into cases (run_key, case_id, bank, customer_id, kind, urgent, opened_at)
               values ($1, $2, $3, $4, $5, $6, $7)
               on conflict (run_key, case_id) do update set kind = excluded.kind returning case_key""",
            run.run_key,
            case_id,
            message["bank"],
            message["customer"]["id"],
            kind,
            urgent,
            self._tools.clock.now(run.run_key),
        )
        await self._file_message(run, message_id, case_key)
        case = CaseFile(self._tools, run, case_key, case_id)
        caller = (await case.callers())[0]
        await case.note(
            "MESSAGE",
            f"Opened the case for {message_id}",
            result=caller.understood["summary"],
            unsure=caller.understood["unsure"],
        )
        self._start(case, kind)

    async def _file_message(self, run: RunningRun, message_id: str, case_key: int) -> None:
        for table in ("messages", "llm_calls"):
            await self._tools.db.execute(
                f"update {table} set case_key = $3 where run_key = $1 and message_id = $2",
                run.run_key,
                message_id,
                case_key,
            )

    async def _reply(
        self, run: RunningRun, message_id: str, text: str, reason: str, case_key: int | None = None
    ) -> None:
        await self._tools.city.reply(run.run_id, message_id, text)
        await add_step(
            self._tools.db,
            run_key=run.run_key,
            case_key=case_key,
            message_id=message_id,
            at=self._tools.clock.now(run.run_key),
            kind="REPLY",
            summary=f"Replied to {message_id}",
            result=text,
            reason=reason,
        )

    def _start(self, case: CaseFile, kind: str) -> None:
        self._spawn(WORKERS[kind](case).work(), case.id)

    def _spawn(self, work, name: str) -> None:
        async def watched() -> None:
            try:
                await work
            except Exception:  # One broken case must not stop the others
                logger.exception("Work on %s stopped", name)

        task = asyncio.create_task(watched())
        self._work.add(task)
        task.add_done_callback(self._work.discard)

    async def _running(self, run_key: int) -> RunningRun:
        run = await store.running_run(self._tools.db, run_key)
        if run is None:
            raise LookupError("The run isn't running")
        if not self._tools.clock.knows(run_key):
            city_time = (await self._tools.city.run(run.run_id))["at"]
            self._tools.clock.set(run_key, datetime.fromisoformat(city_time), run.seconds_per_minute)
        return run
