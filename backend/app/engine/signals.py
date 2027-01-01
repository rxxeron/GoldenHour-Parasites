"""Wakes the cases of a run when a new event is saved."""

import asyncio
import contextlib
from collections import defaultdict
from collections.abc import Awaitable, Callable


class Signals:
    def __init__(self) -> None:
        self._next: defaultdict[int, asyncio.Event] = defaultdict(asyncio.Event)

    def fire(self, run_key: int) -> None:
        if run_key in self._next:
            self._next.pop(run_key).set()

    async def wait(self, run_key: int, seconds: float) -> None:
        """Until the next event, or until the time is up."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._next[run_key].wait(), seconds)

    async def wait_for[Found](
        self, run_key: int, look: Callable[[], Awaitable[Found | None]], seconds: float
    ) -> Found | None:
        """Look now and after every event, until something is found or the time is up."""
        loop = asyncio.get_running_loop()
        give_up_at = loop.time() + seconds
        while True:
            changed = self._next[run_key]  # Taken before looking, so an event in between isn't missed
            if (found := await look()) is not None:
                return found
            left = give_up_at - loop.time()
            if left <= 0:
                return None
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(changed.wait(), left)
