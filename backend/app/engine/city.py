"""Requests to the Byte City API."""

import asyncio
import time
from collections import defaultdict

import httpx

REQUESTS_PER_SECOND = 9  # The city allows 10 for each run
TRIES = 4
NOT_DONE = {429, 500, 503}  # The city did nothing, so the same request can be sent again


class CityError(Exception):
    """The city refused a request. `code` is its fixed error code, such as RUN_FINISHED."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.can_retry = status in NOT_DONE


class City:
    def __init__(self, url: str, key: str):
        self._http = httpx.AsyncClient(
            base_url=f"{url}/v1", headers={"Authorization": f"Bearer {key}"}, timeout=httpx.Timeout(15)
        )
        self._paces: defaultdict[str, Pace] = defaultdict(lambda: Pace(REQUESTS_PER_SECOND))

    async def close(self) -> None:
        await self._http.aclose()

    async def connect_bank(self, run_id: str, bank: str, token: str) -> None:
        await self._send(run_id, "POST", f"/runs/{run_id}/banks/{bank}/connect", {"token": token})

    async def events_after(self, run_id: str, n: int) -> list[dict]:
        return (await self._send(run_id, "GET", f"/runs/{run_id}/inbox?after={n}"))["events"]

    async def reply(self, run_id: str, message_id: str, text: str) -> None:
        await self._send(run_id, "POST", f"/runs/{run_id}/messages/{message_id}/reply", {"message": text})

    async def _send(self, run_id: str, method: str, path: str, body: dict | None = None) -> dict:
        for tries_left in reversed(range(TRIES)):
            await self._paces[run_id].wait()
            response = await self._http.request(method, path, json=body)
            if response.is_success:
                return response.json()
            error = _read_error(response)
            if not (error.can_retry and tries_left):
                raise error
            await asyncio.sleep(TRIES - tries_left)
        raise AssertionError("unreachable")


def _read_error(response: httpx.Response) -> CityError:
    try:
        body = response.json()
        return CityError(response.status_code, body["error"], body["message"])
    except (ValueError, KeyError, TypeError):
        return CityError(response.status_code, "NO_ERROR_CODE", f"HTTP {response.status_code}")


class Pace:
    """Spaces requests out evenly."""

    def __init__(self, per_second: float):
        self._gap = 1 / per_second
        self._next = 0.0

    async def wait(self) -> None:
        now = time.monotonic()
        start = max(now, self._next)
        self._next = start + self._gap
        await asyncio.sleep(start - now)
