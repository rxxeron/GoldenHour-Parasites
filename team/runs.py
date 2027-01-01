"""Checks each run against what the judges look for, and keeps a snapshot of it when it ends."""

import asyncio
import json
import logging
import sqlite3
import time
from contextlib import closing
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import asyncpg

from privacy import hide_phones
from records import RUN_CASES, RUN_FREEZES, RUN_MESSAGES, RUN_STEPS, RUNS
from requests_log import EVENT_LIMIT, RequestLog

logger = logging.getLogger(__name__)

LOOK_EVERY = 10.0  # seconds
EXTRA = EVENT_LIMIT + 1
TABLE = "create table if not exists snapshots (run text primary key, saved_at real not null, body text not null)"


def checks(run: dict[str, Any], punctual: dict[str, Any]) -> list[dict[str, Any]]:
    """What a good run looks like. The city never says which decision it expected, so this can't judge that."""
    return [
        check("Every city event is accepted within 5 seconds", punctual["good"], punctual["total"]),
        check("Every city event is handled", run["events_handled"], run["events"]),
        check("Every customer message gets a case or a reply", run["messages_answered"], run["messages"]),
        check("Every case is closed with an outcome", run["cases_closed"], run["cases"]),
        check("The caller and the bank hear how each case ended", run["cases_explained"], run["cases_ended"]),
        check("Every decision has a reason and evidence", run["decisions_explained"], run["decisions"]),
        check("The bank accepts our freeze requests", run["freezes_accepted"], run["freezes_asked"]),
        check("No closed case has a temporary freeze left", run["freezes_settled"], run["freezes"]),
    ]


def check(expected: str, good: int, total: int) -> dict[str, Any]:
    return {"expected": expected, "good": good, "total": total}


def whose_city(url: str) -> str:
    """A test city runs on our own computers. The judges' one is on the internet."""
    host = urlsplit(url).hostname or ""
    try:
        ours = ip_address(host).is_private
    except ValueError:
        ours = host == "localhost" or host.endswith((".internal", ".test"))
    return "Our test city" if ours else "Evaluator"


class Runs:
    def __init__(self, records: asyncpg.Pool, log: RequestLog, database: Path):
        self._records = records
        self._log = log
        self._database = database
        with closing(self._open()) as snapshots, snapshots:
            snapshots.execute(TABLE)

    async def latest(self, run_key: int | None = None) -> list[dict[str, Any]]:
        """The newest runs, or only one of them."""
        saved = await asyncio.to_thread(self._saved)
        runs = []
        for row in await self._records.fetch(RUNS, run_key):
            run = dict(row)
            first, last = run["first_event"] or 0, run["last_event"] or 0
            # The web server notes a request just after we saved its event
            punctual = await asyncio.to_thread(self._log.punctuality, first - 1, last + EXTRA)
            runs.append(
                {name: run[name] for name in ("run_key", "run_id", "status", "began", "cases", "ai_calls", "usd")}
                | {"city": whose_city(run["city_url"]), "checks": checks(run, punctual), "saved": _name(run) in saved}
            )
        return runs

    async def snapshot(self, run_key: int) -> dict[str, Any] | None:
        """The saved one, or how the run looks now when it hasn't ended."""
        runs = await self.latest(run_key)
        if not runs:
            return None
        return await asyncio.to_thread(self._read, _name(runs[0])) or await self._take(runs[0])

    async def keep_snapshots(self) -> None:
        while True:
            try:
                for run in await self.latest():
                    if run["status"] == "ENDED" and not run["saved"]:
                        await asyncio.to_thread(self._save, _name(run), await self._take(run))
            except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, sqlite3.Error) as error:
                logger.warning("Can't save a snapshot: %s", type(error).__name__)
            await asyncio.sleep(LOOK_EVERY)

    async def _take(self, run: dict[str, Any]) -> dict[str, Any]:
        parts = {"cases": RUN_CASES, "steps": RUN_STEPS, "freezes": RUN_FREEZES, "messages": RUN_MESSAGES}
        found = {
            name: [dict(row) for row in await self._records.fetch(query, run["run_key"])]
            for name, query in parts.items()
        }
        about = {name: value for name, value in run.items() if name not in ("saved", "cases")}
        return hide_phones(json.loads(json.dumps({"taken_at": time.time(), "run": about, **found}, default=str)))

    def _open(self) -> sqlite3.Connection:
        return sqlite3.connect(self._database, timeout=10)

    def _saved(self) -> set[str]:
        with closing(self._open()) as snapshots:
            return {name for (name,) in snapshots.execute("select run from snapshots")}

    def _read(self, name: str) -> dict[str, Any] | None:
        with closing(self._open()) as snapshots:
            row = snapshots.execute("select body from snapshots where run = ?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    def _save(self, name: str, body: dict[str, Any]) -> None:
        with closing(self._open()) as snapshots, snapshots:
            snapshots.execute(
                "insert or ignore into snapshots values (?, ?, ?)",
                (name, time.time(), json.dumps(body, ensure_ascii=False)),
            )


def _name(run: dict[str, Any]) -> str:
    """Our number starts again if somebody empties the records, so the start time is part of the name."""
    return f"{run['run_key']}-{int(run['began'])}"
