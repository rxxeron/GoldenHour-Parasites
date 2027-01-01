"""What a decision rests on: bank transfers, callers' answers and their PDFs. An officer can open each one.

The city may be gone later, so we keep a copy of the transfers and PDFs of every closed case.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime

import asyncpg
import httpx

from app.engine.city import City, CityError
from app.portal.privacy import BANK_OF, Privacy

logger = logging.getLogger(__name__)

KEEP_EVERY = 20  # seconds
MOST_AT_ONCE = 20  # The cases need the city more than we do

# Files that came with a message, or later with an answer that the case used
FILES = """
select c.run_key, r.run_id, sent.at, f.value as file
from cases c join runs r using (run_key)
cross join lateral (
    select files, at from messages where case_key = c.case_key
    union all
    select coalesce(payload #> '{result,attachments}', payload -> 'attachments'), at from events
    where run_key = c.run_key and kind in ('ACTION_RESULT', 'CALLER_UPDATE')
      and coalesce(payload #>> '{result,evidence_id}', payload ->> 'evidence_id') in
          (select unnest(evidence) from steps where case_key = c.case_key)
) as sent (files, at)
cross join lateral jsonb_array_elements(
    case jsonb_typeof(sent.files) when 'array' then sent.files else '[]'::jsonb end
) as f
"""
NOT_KEPT = "not exists (select 1 from kept_evidence k where k.run_key = c.run_key and k.evidence_id = {id})"
FILES_TO_KEEP = f"""{FILES}
where r.city_url = $1 and c.closed_at is not null and {NOT_KEPT.format(id="f.value ->> 'id'")} limit $2"""
TRANSFERS_TO_KEEP = f"""
select distinct c.run_key, r.run_id, e.ref
from cases c join runs r using (run_key) join steps s using (case_key) cross join lateral unnest(s.evidence) as e (ref)
where r.city_url = $1 and c.closed_at is not null and e.ref like 'TX-%' and {NOT_KEPT.format(id="e.ref")} limit $2"""


class OnlyForTheHomeBank(Exception):
    """What a customer wrote or sent stays at their own bank."""


@dataclass(frozen=True)
class CaseFile:
    id: str
    name: str
    content_type: str


@dataclass(frozen=True)
class Evidence:
    title: str
    at: datetime | None
    text: str | None
    facts: list[tuple[str, str]]
    files: list[CaseFile]


async def case_files(db: asyncpg.Pool, case_key: int) -> list[CaseFile]:
    rows = await db.fetch(f"{FILES} where c.case_key = $1 order by sent.at", case_key)
    return _as_files([row["file"] for row in rows])


class EvidenceRoom:
    """`bank` is the bank of the officer who asks. An admin has none and sees everything."""

    def __init__(self, db: asyncpg.Pool, city: City, city_url: str):
        self._db = db
        self._city = city
        self._city_url = city_url

    async def keep_copies(self) -> None:
        while True:
            try:
                await self.keep_new_ones()
            except (asyncpg.PostgresError, asyncpg.InterfaceError, httpx.HTTPError, CityError, OSError) as error:
                logger.warning("Can't keep evidence now: %s", type(error).__name__)
            await asyncio.sleep(KEEP_EVERY)

    async def keep_new_ones(self) -> None:
        for row in await self._db.fetch(FILES_TO_KEEP, self._city_url, MOST_AT_ONCE):
            await self._fetch_file(row["run_key"], row["run_id"], row["file"])
        for row in await self._db.fetch(TRANSFERS_TO_KEEP, self._city_url, MOST_AT_ONCE):
            await self._fetch_transfer(row["run_key"], row["run_id"], row["ref"])

    async def open(self, case_key: int, evidence_id: str, bank: str | None) -> Evidence | None:
        """None when this case has no such evidence, or doesn't involve this bank."""
        case = await self._case(case_key, bank)
        query = "select exists (select 1 from steps where case_key = $1 and $2 = any(evidence))"
        if case is None or not await self._db.fetchval(query, case_key, evidence_id):
            return None
        if evidence_id.startswith("TX-"):
            return await self._transfer(case, evidence_id, bank)
        if evidence_id.startswith("ST-"):
            return await self._answer(case, evidence_id, bank)
        return None

    async def file(self, case_key: int, file_id: str, bank: str | None) -> bytes | None:
        """The PDF itself."""
        case = await self._case(case_key, bank)
        if case is None:
            return None
        _only_home(case, bank)
        rows = await self._db.fetch(f"{FILES} where c.case_key = $1 and f.value ->> 'id' = $2", case_key, file_id)
        if not rows:
            return None
        query = "select file from kept_evidence where run_key = $1 and evidence_id = $2"
        body = await self._db.fetchval(query, case["run_key"], file_id)
        if body is None and case["city_url"] == self._city_url:
            body = await self._fetch_file(case["run_key"], case["run_id"], rows[0]["file"])
        return body

    async def _case(self, case_key: int, bank: str | None) -> asyncpg.Record | None:
        return await self._db.fetchrow(
            """select c.case_key, c.run_key, c.bank, r.run_id, r.city_url from cases c join runs r using (run_key)
               where c.case_key = $1 and ($2::text is null or c.bank = $2 or exists (
                   select 1 from freezes f where f.case_key = c.case_key and f.bank = $2
               ))""",
            case_key,
            bank,
        )

    async def _transfer(self, case: asyncpg.Record, ref: str, bank: str | None) -> Evidence | None:
        query = "select record from kept_evidence where run_key = $1 and evidence_id = $2"
        record = await self._db.fetchval(query, case["run_key"], ref)
        if record is None and case["city_url"] == self._city_url:
            record = await self._fetch_transfer(case["run_key"], case["run_id"], ref)
        if record is None:
            return None
        privacy = await Privacy.of(self._db, bank) if bank else None
        names = (privacy or await Privacy.of(self._db, "")).names

        def account(side: str) -> str:
            account_id = record.get(f"{side}_account") or "not shared by the bank"
            if privacy and account_id[:2] in BANK_OF:
                hidden = privacy.hide_accounts(account_id)
                if hidden != account_id:
                    return hidden
            return f"{account_id} at {names.get(record.get(f'{side}_bank'), 'an unknown bank')}"

        facts = [("Amount", f"{record['amount']:,} Tk"), ("From", account("from")), ("To", account("to"))]
        # A note can hold private words, so it is only for the banks of the two accounts and of the victim
        if record.get("memo") and (not bank or bank in (case["bank"], record.get("from_bank"), record.get("to_bank"))):
            facts.append(("Note", record["memo"]))
        return Evidence(f"Transfer {ref}", datetime.fromisoformat(record["at"]), None, facts, [])

    async def _answer(self, case: asyncpg.Record, evidence_id: str, bank: str | None) -> Evidence | None:
        _only_home(case, bank)
        row = await self._db.fetchrow(
            """select e.at, coalesce(e.payload -> 'result', e.payload) as answer,
                      coalesce(e.payload ->> 'info', a.request ->> 'info') as info
               from events e left join actions a on a.case_key = $3 and a.action_id = e.payload ->> 'action_id'
               where e.run_key = $1 and e.kind in ('ACTION_RESULT', 'CALLER_UPDATE')
                 and coalesce(e.payload #>> '{result,evidence_id}', e.payload ->> 'evidence_id') = $2
               order by e.n limit 1""",
            case["run_key"],
            evidence_id,
            case["case_key"],
        )
        if row is None:
            return None
        text = row["answer"].get("text") or None
        if bank:
            text = (await Privacy.of(self._db, bank)).hide_accounts(text)
        asked = (row["info"] or "more").replace("_", " ").lower()
        return Evidence(
            f"Caller's answer {evidence_id}",
            row["at"],
            text,
            [("We asked for", asked)],
            _as_files(row["answer"].get("attachments") or []),
        )

    async def _fetch_file(self, run_key: int, run_id: str, file: dict) -> bytes | None:
        try:
            body = await self._city.download(run_id, file["url"])
        except CityError as error:
            if error.can_retry:
                raise
            body = None  # The city has no such file, so don't ask again
        await self._keep(run_key, file["id"], file=body)
        return body

    async def _fetch_transfer(self, run_key: int, run_id: str, ref: str) -> dict | None:
        try:
            record = await self._city.transfer(run_id, ref)
        except CityError as error:
            if error.can_retry:
                raise
            record = None
        await self._keep(run_key, ref, record=record)
        return record

    async def _keep(
        self, run_key: int, evidence_id: str, record: dict | None = None, file: bytes | None = None
    ) -> None:
        await self._db.execute(
            """insert into kept_evidence (run_key, evidence_id, record, file) values ($1, $2, $3, $4)
               on conflict do nothing""",
            run_key,
            evidence_id,
            record,
            file,
        )


def _only_home(case: asyncpg.Record, bank: str | None) -> None:
    if bank and case["bank"] != bank:
        raise OnlyForTheHomeBank


def _as_files(files: list[dict]) -> list[CaseFile]:
    by_id = {
        file["id"]: CaseFile(file["id"], str(file.get("name") or file["id"]), str(file.get("content_type") or ""))
        for file in files
        if isinstance(file, dict) and file.get("id")
    }
    return list(by_id.values())
