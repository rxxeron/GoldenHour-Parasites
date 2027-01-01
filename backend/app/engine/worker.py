"""Handles saved events in the background, so that the event API can answer at once."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

import asyncpg

from app.engine import store
from app.engine.city import CityError
from app.engine.store import Event
from app.log_privacy import hide_phones

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
MAX_LOOKUP_ATTEMPTS = 12  # Out-of-order events waiting for RUN_STARTED or gap catch-up
CHECK_EVERY = 2.0  # seconds
MAX_CONCURRENT = 10  # Keep DB pool headroom for /events acks and portal requests

Handler = Callable[[Event], Awaitable[None]]


class Worker:
    """An event waits in the database until its handler finishes, so a restart loses nothing.

    The same event can therefore reach a handler twice, and a handler must be safe to repeat.
    """

    def __init__(self, db: asyncpg.Pool, handlers: dict[str, Handler]):
        self._db = db
        self._handlers = handlers
        self._wake = asyncio.Event()
        self._busy: dict[tuple[int, int], asyncio.Task] = {}
        self._limit = asyncio.Semaphore(MAX_CONCURRENT)

    def wake(self) -> None:
        self._wake.set()

    async def stop(self) -> None:
        tasks = list(self._busy.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def run(self) -> None:
        while True:
            self._wake.clear()
            try:
                self._start_waiting(await store.waiting_events(self._db))
            except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError):
                logger.exception("Can't read the waiting events")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), CHECK_EVERY)

    def _start_waiting(self, events: list[Event]) -> None:
        for event in events:
            if event.key not in self._busy:
                self._busy[event.key] = asyncio.create_task(self._handle(event))

    async def _handle(self, event: Event) -> None:
        try:
            async with self._limit:
                if handler := self._handlers.get(event.kind):
                    await handler(event)
                await store.mark_handled(self._db, event)
        except Exception as error:  # One bad event must not stop the others
            logger.warning("Event %s of %s (%s) failed: %s", event.n, event.run_id, event.kind, error)
            message = hide_phones(str(error) or type(error).__name__)
            await store.mark_failed(self._db, event, message, _retry_after(event, error))
        finally:
            del self._busy[event.key]


def _retry_after(event: Event, error: Exception) -> float | None:
    """Seconds until the next attempt, or None when another attempt can't help."""
    refused = isinstance(error, CityError) and not error.can_retry
    limit = MAX_LOOKUP_ATTEMPTS if isinstance(error, LookupError) else MAX_ATTEMPTS
    if refused or event.attempts + 1 >= limit:
        return None
    return min(2.0**event.attempts, 10.0)
