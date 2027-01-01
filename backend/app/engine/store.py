"""Runs and events in the database."""

from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class Event:
    """An event that still needs work."""

    run_key: int
    run_id: str
    n: int
    kind: str
    payload: dict
    attempts: int

    @property
    def key(self) -> tuple[int, int]:
        return self.run_key, self.n


@dataclass(frozen=True)
class Run:
    run_key: int
    run_id: str


@dataclass(frozen=True)
class RunningRun(Run):
    ends_at: datetime
    seconds_per_minute: int


async def save_event(db: asyncpg.Pool, city_url: str, payload: dict) -> tuple[Run, bool]:
    """Save an event once. Returns its run, and whether the event is new."""
    run_id, n = payload["run_id"], payload["n"]
    async with db.acquire() as connection, connection.transaction():
        # Two events of a new run can arrive together. Only one of them may open the run.
        await connection.execute("select pg_advisory_xact_lock(hashtext($1))", f"{city_url} {run_id}")
        latest = await connection.fetchrow(
            "select run_key, status from runs where city_url = $1 and run_id = $2 order by run_key desc limit 1",
            city_url,
            run_id,
        )
        run_key = latest["run_key"] if latest else None
        status = latest["status"] if latest else None
        stored = await connection.fetchval("select payload from events where run_key = $1 and n = $2", run_key, n)
        if run_key is None or _belongs_to_a_newer_run(status, stored, payload):
            run_key = await _open_run(connection, city_url, run_id)
        saved = await connection.fetchval(
            """insert into events (run_key, n, kind, at, payload) values ($1, $2, $3, $4, $5)
               on conflict do nothing returning true""",
            run_key,
            n,
            payload["kind"],
            datetime.fromisoformat(payload["at"]),
            payload,
        )
        if saved:
            await _update_run(connection, run_key, payload)
    return Run(run_key, run_id), bool(saved)


def _belongs_to_a_newer_run(status: str | None, stored: dict | None, payload: dict) -> bool:
    """A new bank token or a new start after an ended run means another run reused the same run_id."""
    if payload["kind"] == "BANK_JOINED" and stored is not None and stored.get("token") != payload["token"]:
        return True
    return status == "ENDED" and payload["kind"] in ("BANK_JOINED", "RUN_STARTED")


async def _open_run(connection: asyncpg.Connection, city_url: str, run_id: str) -> int:
    await connection.execute(
        "update runs set status = 'ENDED' where city_url = $1 and run_id = $2 and status <> 'ENDED'",
        city_url,
        run_id,
    )
    return await connection.fetchval(
        "insert into runs (city_url, run_id) values ($1, $2) returning run_key", city_url, run_id
    )


async def _update_run(connection: asyncpg.Connection, run_key: int, payload: dict) -> None:
    if payload["kind"] == "RUN_STARTED":
        await connection.execute(
            """update runs set status = 'RUNNING', starts_at = $2, ends_at = $3, seconds_per_minute = $4
               where run_key = $1 and status <> 'ENDED'""",
            run_key,
            datetime.fromisoformat(payload["starts_at"]),
            datetime.fromisoformat(payload["ends_at"]),
            payload["seconds_per_minute"],
        )
    elif payload["kind"] == "RUN_ENDED":
        await end_run(connection, run_key)


async def end_run(db: asyncpg.Pool | asyncpg.Connection, run_key: int) -> None:
    await db.execute("update runs set status = 'ENDED' where run_key = $1", run_key)
    await db.execute(
        """update events set handled_at = now(), error = coalesce(error, 'RUN_ENDED')
           where run_key = $1 and handled_at is null""",
        run_key,
    )


async def open_runs(db: asyncpg.Pool, city_url: str) -> list[Run]:
    rows = await db.fetch("select run_key, run_id from runs where city_url = $1 and status <> 'ENDED'", city_url)
    return [Run(**row) for row in rows]


async def running_run(db: asyncpg.Pool, run_key: int) -> RunningRun | None:
    row = await db.fetchrow(
        "select run_key, run_id, ends_at, seconds_per_minute from runs where run_key = $1 and status = 'RUNNING'",
        run_key,
    )
    return RunningRun(**row) if row else None


async def find_event(db: asyncpg.Pool, run_key: int, kind: str, fields: dict) -> dict | None:
    """The first event of this kind with these fields."""
    return await db.fetchval(
        "select payload from events where run_key = $1 and kind = $2 and payload @> $3 order by n limit 1",
        run_key,
        kind,
        fields,
    )


async def last_event_before_a_gap(db: asyncpg.Pool, run_key: int) -> tuple[int, bool]:
    """The number up to which we have every event, and whether later ones are already here."""
    row = await db.fetchrow(
        """select coalesce(max(n) filter (where n = position), 0) as complete, coalesce(max(n), 0) as latest
           from (select n, row_number() over (order by n) as position
                 from events where run_key = $1) as numbered""",
        run_key,
    )
    return row["complete"], row["latest"] > row["complete"]


async def waiting_events(db: asyncpg.Pool) -> list[Event]:
    rows = await db.fetch(
        """select run_key, run_id, n, kind, payload, attempts from events join runs using (run_key)
           where handled_at is null and retry_at <= now() and runs.status <> 'ENDED'
           order by run_key, n limit 50"""
    )
    return [Event(**row) for row in rows]


async def mark_handled(db: asyncpg.Pool, event: Event) -> None:
    await db.execute("update events set handled_at = now() where run_key = $1 and n = $2", event.run_key, event.n)


async def mark_failed(db: asyncpg.Pool, event: Event, error: str, retry_after: float | None) -> None:
    """Keep the error. Without `retry_after`, the event isn't tried again."""
    await db.execute(
        """update events set attempts = attempts + 1, error = $3,
                  retry_at = now() + make_interval(secs => coalesce($4::float8, 0)),
                  handled_at = case when $4::float8 is null then now() end
           where run_key = $1 and n = $2""",
        event.run_key,
        event.n,
        error,
        retry_after,
    )
