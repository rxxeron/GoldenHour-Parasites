"""Saves the city's events, and fetches the ones we missed."""

import asyncio
import logging

import asyncpg
import httpx

from app.engine import store
from app.engine.city import City, CityError
from app.engine.signals import Signals
from app.engine.store import Run
from app.engine.worker import Worker

logger = logging.getLogger(__name__)


class Intake:
    def __init__(self, db: asyncpg.Pool, city: City, worker: Worker, signals: Signals, city_url: str):
        self._db = db
        self._city = city
        self._worker = worker
        self._signals = signals
        self._city_url = city_url
        self._catching_up: dict[int, asyncio.Task] = {}

    async def receive(self, payload: dict) -> None:
        """Save one event. Returns as soon as it is safe, because the city waits only 5 seconds."""
        run, is_new = await store.save_event(self._db, self._city_url, payload)
        if not is_new:
            return
        self._worker.wake()
        self._signals.fire(run.run_key)
        if run.run_key not in self._catching_up:
            task = asyncio.create_task(self._check_gap(run))
            self._catching_up[run.run_key] = task
            task.add_done_callback(lambda _: self._catching_up.pop(run.run_key, None))

    async def _check_gap(self, run: Run) -> None:
        try:
            _, has_gap = await store.last_event_before_a_gap(self._db, run.run_key)
            if has_gap:
                await self.catch_up(run)
        except Exception:
            logger.exception("Gap check failed for %s", run.run_id)

    async def stop(self) -> None:
        tasks = list(self._catching_up.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def catch_up_all(self) -> None:
        """After a restart, fetch what each unfinished run sent while we were away."""
        for run in await store.open_runs(self._db, self._city_url):
            await self.catch_up(run)

    async def catch_up(self, run: Run) -> None:
        complete, _ = await store.last_event_before_a_gap(self._db, run.run_key)
        try:
            missed = await self._city.events_after(run.run_id, complete)
        except CityError as error:
            logger.warning("Can't catch up with %s: %s", run.run_id, error)
            if error.code == "RUN_NOT_FOUND":
                await store.end_run(self._db, run.run_key)
            return
        except httpx.HTTPError as error:
            logger.warning("Can't reach the city to catch up with %s: %r", run.run_id, error)
            return
        for payload in missed:
            await store.save_event(self._db, self._city_url, payload)
        self._worker.wake()
        self._signals.fire(run.run_key)
