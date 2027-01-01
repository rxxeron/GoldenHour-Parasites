"""Receives every customer message and decides which case it belongs to, if any."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime

from app.cases import replies
from app.cases.casefile import CaseFile, Tools
from app.cases.release import ReleaseCase
from app.cases.rule_change import confirm_again
from app.cases.theft import TheftCase
from app.cases.understand import named_transfers, understand
from app.engine import store
from app.engine.store import Event, RunningRun
from app.llm.costs import CaseRef, add_message_cost_to_case
from app.llm.messages import MessageFacts
from app.records import add_step
from app.rules.questions import answer_question

logger = logging.getLogger(__name__)

WORKERS = {"THEFT": TheftCase, "RELEASE": ReleaseCase}
MAX_CASE_RETRIES = 6
CASE_RETRY_CAP_SECONDS = 15.0


class Desk:
    def __init__(self, tools: Tools):
        self._tools = tools
        self._work: set[asyncio.Task] = set()
        self._active_cases: dict[int, asyncio.Task] = {}

    async def resume(self) -> None:
        """After a restart, go on with every case that is still open."""
        for row in await self._tools.db.fetch(
            """select case_key, case_id, kind, run_key from cases join runs using (run_key)
               where closed_at is null and runs.status = 'RUNNING'"""
        ):
            run = await self._running(row["run_key"])
            self._start(CaseFile(self._tools, run, row["case_key"], row["case_id"]), row["kind"])
        for row in await self._tools.db.fetch(
            """select distinct on (f.run_key, f.freeze_id) f.run_key, f.freeze_id, c.document
               from freezes f join runs using (run_key) join rule_changes c on c.run_key = f.run_key and c.bank = f.bank
               where f.status = 'UNDER_REVIEW' and runs.status = 'RUNNING'
               order by f.run_key, f.freeze_id, c.changed_at desc"""
        ):
            run = await self._running(row["run_key"])
            self._spawn(confirm_again(self._tools, run, row["freeze_id"], row["document"]), row["freeze_id"])

    async def stop(self) -> None:
        for task in self._work:
            task.cancel()
        await asyncio.gather(*self._work, return_exceptions=True)

    async def on_message(self, event: Event) -> None:
        run = await self._running(event.run_key)
        message = event.payload
        if await self._already_handled(run.run_key, message["id"]):
            return
        facts = await self._understand(run, message)
        if facts.wants in ("REPORT_THEFT", "UNDO_PAYMENT"):  # Which of the two it is, the records show
            await self._report_theft(run, message, facts)
        elif facts.wants == "LIFT_FREEZE":
            await self._open(run, message, "RELEASE", urgent=False)
        elif facts.wants == "ACCOUNT_DETAILS" and facts.own_account is False:
            reason = "Only the owner may hear about an account"
            await self._reply(run, message["id"], replies.OWNER_ONLY[facts.language], reason)
        elif facts.wants == "ASK_QUESTION":
            await self._answer(run, message, facts)
        else:
            await self._reply(run, message["id"], replies.CANT_ANSWER_YET[facts.language], facts.summary)

    async def on_rule_change(self, event: Event) -> None:
        """Read the new rule, then confirm every freeze that the change put under review."""
        run = await self._running(event.run_key)
        await self._tools.db.execute(
            """update freezes set status = 'UNDER_REVIEW'
               where run_key = $1 and freeze_id = any($2) and status = 'ACTIVE'""",
            run.run_key,
            event.payload["freezes_under_review"],
        )
        await self._tools.rules.change(run.run_key, event.payload)
        for freeze_id in event.payload["freezes_under_review"]:
            self._spawn(confirm_again(self._tools, run, freeze_id, event.payload["document"]["id"]), freeze_id)

    async def on_freeze_lapsed(self, event: Event) -> None:
        """The money is loose again. The case sees that when it wakes up."""
        await self._tools.db.execute(
            "update freezes set status = 'LAPSED' where run_key = $1 and freeze_id = $2 and kind = 'TEMPORARY'",
            event.run_key,
            event.payload["freeze_id"],
        )
        self._tools.signals.fire(event.run_key)

    async def _understand(self, run: RunningRun, message: dict) -> MessageFacts:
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
            return MessageFacts.model_validate(saved)
        frozen = False
        for account_id in customer["accounts"]:
            account = await self._tools.city.account(run.run_id, account_id)
            frozen = frozen or any(
                freeze.get("status") in ("ACTIVE", "UNDER_REVIEW") for freeze in account.get("freezes", [])
            )
        facts = await understand(self._tools.llm, message, frozen, CaseRef(run.run_key, message_id=message_id))
        await db.execute(
            "update messages set understood = $3 where run_key = $1 and message_id = $2",
            run.run_key,
            message_id,
            facts.model_dump(mode="json"),
        )
        return facts

    async def _report_theft(self, run: RunningRun, message: dict, facts: MessageFacts) -> None:
        known = await self._known_case(run, message, facts)
        if known is None:
            await self._open(run, message, "THEFT", urgent=True)
            return
        message_id = message["id"]
        if known["closed_at"]:
            text = replies.REPORT_RECEIVED if facts.own_account is False else replies.ALREADY_HANDLED
            await self._reply(run, message_id, text[facts.language], f"Case {known['case_id']} covers it")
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
            reason=facts.summary,
        )
        self._tools.signals.fire(run.run_key)
        if facts.own_account is False:
            text = replies.REPORT_RECEIVED[facts.language]
            await self._reply(run, message_id, text, "The writer doesn't own the account", known["case_key"])

    async def _answer(self, run: RunningRun, message: dict, facts: MessageFacts) -> None:
        question = facts.question or message["text"]
        answer = await answer_question(
            self._tools.db,
            self._tools.llm,
            message["bank"],
            question,
            language=facts.language,
            now=self._tools.clock.now(run.run_key),
            case=CaseRef(run.run_key, message_id=message["id"]),
        )
        if answer:
            await self._reply(run, message["id"], answer.text, f"They asked: {question}", documents=answer.sources)
        else:
            reason = f"No document or notice clearly answers this: {question}"
            await self._reply(run, message["id"], replies.CANT_ANSWER_YET[facts.language], reason)

    async def _known_case(self, run: RunningRun, message: dict, facts: MessageFacts):
        """A case about the same theft: the same transfer, the same victim, or a relative of the victim."""
        refs = list(named_transfers(message["text"], message["transfer_ref"], facts))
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
            facts.owner_name,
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
            result=caller.facts.summary,
            unsure=caller.facts.unsure,
        )
        if caller.facts.gives_orders:
            await case.note("WARNING", "The message tries to give our system orders. We read it only as a claim")
        self._start(case, kind)

    async def _file_message(self, run: RunningRun, message_id: str, case_key: int) -> None:
        await self._tools.db.execute(
            "update messages set case_key = $3 where run_key = $1 and message_id = $2",
            run.run_key,
            message_id,
            case_key,
        )
        await add_message_cost_to_case(self._tools.db, run_key=run.run_key, message_id=message_id, case_key=case_key)

    async def _reply(
        self,
        run: RunningRun,
        message_id: str,
        text: str,
        reason: str,
        case_key: int | None = None,
        documents: Sequence[str] = (),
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
            documents=documents,
        )

    async def _already_handled(self, run_key: int, message_id: str) -> bool:
        """True if this message was already filed into a case or replied to before a restart."""
        return bool(
            await self._tools.db.fetchval(
                """select exists(select 1 from messages where run_key = $1 and message_id = $2 and case_key is not null)
                   or exists(select 1 from steps where run_key = $1 and message_id = $2 and kind = 'REPLY')""",
                run_key,
                message_id,
            )
        )

    def _start(self, case: CaseFile, kind: str) -> None:
        existing = self._active_cases.get(case.key)
        if existing is not None and not existing.done():
            return

        async def run_with_retries() -> None:
            for attempt in range(MAX_CASE_RETRIES + 1):
                try:
                    await WORKERS[kind](case).work()
                    return
                except Exception:  # One broken case must not stop the others
                    if attempt >= MAX_CASE_RETRIES or case.minutes_left <= -1:
                        logger.exception("Work on %s stopped after %s attempt(s)", case.id, attempt + 1)
                        return
                    still_open = await self._tools.db.fetchval(
                        """select exists(
                               select 1 from cases c join runs r using (run_key)
                               where c.case_key = $1 and c.closed_at is null and r.status = 'RUNNING'
                           )""",
                        case.key,
                    )
                    if not still_open:
                        return
                    delay = min(float(2**attempt), CASE_RETRY_CAP_SECONDS)
                    logger.warning(
                        "Work on %s failed (attempt %s/%s); retrying in %.0fs",
                        case.id,
                        attempt + 1,
                        MAX_CASE_RETRIES + 1,
                        delay,
                        exc_info=True,
                    )
                    await asyncio.sleep(delay)

        task = self._spawn(run_with_retries(), case.id)
        self._active_cases[case.key] = task
        task.add_done_callback(lambda _: self._active_cases.pop(case.key, None))

    def _spawn(self, work, name: str) -> asyncio.Task:
        async def watched() -> None:
            try:
                await work
            except Exception:  # One broken case must not stop the others
                logger.exception("Work on %s stopped", name)

        task = asyncio.create_task(watched())
        self._work.add(task)
        task.add_done_callback(self._work.discard)
        return task

    async def _running(self, run_key: int) -> RunningRun:
        run = await store.running_run(self._tools.db, run_key)
        if run is None:
            raise LookupError("The run isn't running")
        if not self._tools.clock.knows(run_key):
            city_time = (await self._tools.city.run(run.run_id))["at"]
            self._tools.clock.set(run_key, datetime.fromisoformat(city_time), run.seconds_per_minute)
        return run
