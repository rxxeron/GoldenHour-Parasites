"""A flood of sign-ins must not slow down the event API."""

import asyncio

import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException

from app.portal import passwords
from app.portal.floods import MOST_TRIES, WINDOW, TryLimit, not_a_flood


def request_from(address: str | None) -> Request:
    headers = [(b"x-forwarded-for", address.encode())] if address else []
    return Request({"type": "http", "headers": headers, "app": FastAPI()})


def test_an_address_gets_only_so_many_tries():
    limit = TryLimit(most=3, window=60)
    assert [limit.allows("a", now) for now in (0, 1, 2, 3)] == [True, True, True, False]
    assert limit.allows("b", 3)  # Others are not held back
    assert limit.allows("a", 61)  # The first try is old enough now


def test_a_refused_try_does_not_make_the_wait_longer():
    limit = TryLimit(most=1, window=60)
    assert limit.allows("a", 0)
    assert not limit.allows("a", 59)
    assert limit.allows("a", 61)


def test_too_many_tries_get_a_429():
    for _ in range(MOST_TRIES):
        not_a_flood(request_from("203.0.113.7"))
    with pytest.raises(HTTPException) as refused:
        not_a_flood(request_from("203.0.113.7"))
    assert refused.value.status_code == 429
    assert refused.value.headers["Retry-After"] == str(int(WINDOW))


async def test_passwords_are_checked_one_at_a_time_and_the_queue_is_short(monkeypatch):
    running = most_running = 0

    async def slow(*_, **__) -> bytes:
        nonlocal running, most_running
        running += 1
        most_running = max(most_running, running)
        await asyncio.sleep(0.01)
        running -= 1
        return b"hash"

    monkeypatch.setattr(asyncio, "to_thread", slow)
    checks = [asyncio.create_task(passwords.hash_password("long enough")) for _ in range(passwords.MOST_WAITING)]
    await asyncio.sleep(0)
    with pytest.raises(HTTPException) as refused:
        not_a_flood(request_from(None))
    assert refused.value.status_code == 429
    await asyncio.gather(*checks)
    assert most_running == 1
    not_a_flood(request_from(None))  # Open again once the queue is empty
