"""Keeps a flood of sign-ins from slowing down the event API. Checking a password is slow on purpose."""

import time
from collections import deque

from fastapi import HTTPException, Request

from app.portal import passwords

MOST_TRIES = 15
MOST_EMAIL_TRIES = 10
MOST_EMAIL_UNDER_SPRAY = 5
MOST_GLOBAL_TRIES = 30
WINDOW = 60.0  # seconds
SPRAY_WINDOW = 30.0  # seconds
MOST_ADDRESSES = 10_000  # Forget old ones above this, so that a flood can't fill the memory


class TryLimit:
    """Counts the recent tries of each address."""

    def __init__(self, most: int = MOST_TRIES, window: float = WINDOW):
        self._most = most
        self._window = window
        self._tries: dict[str, deque[float]] = {}

    def _prune_global(self, now: float) -> None:
        if len(self._tries) > MOST_ADDRESSES:
            self._tries = {who: tries for who, tries in self._tries.items() if tries[-1] > now - self._window}
            if len(self._tries) > MOST_ADDRESSES:
                excess = len(self._tries) - MOST_ADDRESSES
                for stale in list(self._tries)[:excess]:
                    del self._tries[stale]

    def count(self, address: str, now: float) -> int:
        tries = self._tries.get(address)
        if not tries:
            return 0
        cutoff = now - self._window
        while tries and tries[0] <= cutoff:
            tries.popleft()
        if not tries:
            self._tries.pop(address, None)
            return 0
        return len(tries)

    def allows(self, address: str, now: float) -> bool:
        self._prune_global(now)
        tries = self._tries.setdefault(address, deque(maxlen=self._most))
        if len(tries) == self._most and tries[0] > now - self._window:
            return False
        tries.append(now)
        return True

    def clear(self, address: str) -> None:
        self._tries.pop(address, None)

    def refund(self, address: str) -> None:
        """Undo one counted try so honest logins or rejected spray probes don't consume unrelated budget."""
        tries = self._tries.get(address)
        if tries:
            tries.pop()
            if not tries:
                self._tries.pop(address, None)


_limit = TryLimit()
_email_limit = TryLimit(most=MOST_EMAIL_TRIES, window=WINDOW)
_global_limit = TryLimit(most=MOST_GLOBAL_TRIES, window=WINDOW)
_spray_ip = TryLimit(most=MOST_TRIES, window=SPRAY_WINDOW)
_spray_global = TryLimit(most=MOST_GLOBAL_TRIES, window=SPRAY_WINDOW)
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
    """For sign-up and direct flood checks."""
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


def start_sign_in(request: Request, email: str) -> bool:
    """Gate a sign-in attempt. Returns True if this IP or server is under a password spray.

    When under a spray, unknown emails are rejected with 429 before scrypt, while real accounts
    with fewer than MOST_EMAIL_UNDER_SPRAY recent failures can still sign in cleanly.
    """
    if passwords.too_many_waiting():
        raise HTTPException(429, "Too many people are signing in. Try again in a moment.", {"Retry-After": "5"})
    now = time.monotonic()
    norm = email.strip().lower()
    address = _client_address(request)
    under_spray = bool(address) and (
        _spray_ip.count(address, now) >= MOST_TRIES or _spray_global.count("all", now) >= MOST_GLOBAL_TRIES
    )
    email_cap = MOST_EMAIL_UNDER_SPRAY if under_spray else MOST_EMAIL_TRIES
    if _email_limit.count(norm, now) >= email_cap:
        raise HTTPException(429, "Too many tries for this email. Wait a minute.", {"Retry-After": str(int(WINDOW))})
    _email_limit.allows(norm, now)
    if address and not under_spray:
        _spray_ip.allows(address, now)
        _spray_global.allows("all", now)
    return under_spray


def reject_spray_probe(email: str) -> None:
    """Undo the email reservation for a nonexistent sprayed email and raise 429."""
    _email_limit.refund(email.strip().lower())
    raise HTTPException(
        429, "Too many sign-in tries right now. Try again shortly.", {"Retry-After": str(int(SPRAY_WINDOW))}
    )


def refund_sign_in(request: Request, email: str, *, under_spray: bool = False) -> None:
    """Refund IP/global/email try budgets after a valid sign-in so shared-NAT judges aren't throttled."""
    clear_email_flood(email)
    if not under_spray and (address := _client_address(request)):
        _spray_ip.refund(address)
        _spray_global.refund("all")
