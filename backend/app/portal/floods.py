"""Keeps a flood of sign-ins from slowing down the event API. Checking a password is slow on purpose."""

import time
from collections import deque

from fastapi import HTTPException, Request

from app.portal import passwords

MOST_TRIES = 20
WINDOW = 60.0  # seconds
MOST_ADDRESSES = 10_000  # Forget old ones above this, so that a flood can't fill the memory


class TryLimit:
    """Counts the recent tries of each address."""

    def __init__(self, most: int = MOST_TRIES, window: float = WINDOW):
        self._most = most
        self._window = window
        self._tries: dict[str, deque[float]] = {}

    def allows(self, address: str, now: float) -> bool:
        if len(self._tries) > MOST_ADDRESSES:
            self._tries = {who: tries for who, tries in self._tries.items() if tries[-1] > now - self._window}
        tries = self._tries.setdefault(address, deque(maxlen=self._most))
        if len(tries) == self._most and tries[0] > now - self._window:
            return False
        tries.append(now)
        return True


_limit = TryLimit()


def not_a_flood(request: Request) -> None:
    """For the routes that check or make a password."""
    # Online, our proxy puts the visitor's address here, and replaces whatever the visitor wrote.
    address = request.headers.get("x-forwarded-for")
    if address and not _limit.allows(address, time.monotonic()):
        raise HTTPException(429, "Too many tries. Wait a minute.", {"Retry-After": "60"})
    if passwords.too_many_waiting():
        raise HTTPException(429, "Too many people are signing in. Try again in a moment.", {"Retry-After": "5"})
