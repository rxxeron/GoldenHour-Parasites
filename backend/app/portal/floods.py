"""Keeps a flood of sign-ins from slowing down the event API. Checking a password is slow on purpose."""

import time
from collections import deque

from fastapi import HTTPException, Request

from app.portal import passwords

MOST_TRIES = 60
MOST_EMAIL_TRIES = 10
MOST_GLOBAL_TRIES = 200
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
            if len(self._tries) > MOST_ADDRESSES:
                excess = len(self._tries) - MOST_ADDRESSES
                for stale in list(self._tries)[:excess]:
                    del self._tries[stale]
        tries = self._tries.setdefault(address, deque(maxlen=self._most))
        if len(tries) == self._most and tries[0] > now - self._window:
            return False
        tries.append(now)
        return True

    def clear(self, address: str) -> None:
        self._tries.pop(address, None)


_limit = TryLimit()
_email_limit = TryLimit(most=MOST_EMAIL_TRIES, window=WINDOW)
_global_limit = TryLimit(most=MOST_GLOBAL_TRIES, window=WINDOW)
_LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "testclient"})


def _client_address(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        # Take the rightmost hop added by our proxy, so a visitor cannot spoof the left side.
        return forwarded.split(",")[-1].strip() or None
    if request.client and request.client.host not in _LOCAL_HOSTS:
        return request.client.host
    return None


def not_a_flood(request: Request) -> None:
    """For the routes that check or make a password."""
    address = _client_address(request)
    now = time.monotonic()
    if address and not _limit.allows(address, now):
        raise HTTPException(429, "Too many tries. Wait a minute.", {"Retry-After": str(int(WINDOW))})
    if address and not _global_limit.allows("all", now):
        raise HTTPException(429, "Too many sign-in tries right now. Wait a minute.", {"Retry-After": str(int(WINDOW))})
    if passwords.too_many_waiting():
        raise HTTPException(429, "Too many people are signing in. Try again in a moment.", {"Retry-After": "5"})


def not_an_email_flood(email: str) -> None:
    """Stops repeated guesses against one account, even when requests rotate IP addresses."""
    if not _email_limit.allows(email.strip().lower(), time.monotonic()):
        raise HTTPException(429, "Too many tries for this email. Wait a minute.", {"Retry-After": str(int(WINDOW))})


def clear_email_flood(email: str) -> None:
    """A valid sign-in resets the per-email counter so normal users are not locked out."""
    _email_limit.clear(email.strip().lower())
