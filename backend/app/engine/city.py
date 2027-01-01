"""Requests to the Byte City API."""

import asyncio
import time
from collections import defaultdict

import httpx

REQUESTS_PER_SECOND = 9  # The city allows 10 for each run
TRIES = 4
NO_RUN = ""  # For the bank documents, which have a limit of their own
NOT_DONE = {429, 500, 502, 503}  # Safe to retry; 504 may have taken effect and is handled by CaseFile


class CityError(Exception):
    """The city refused a request. `code` is its fixed error code, such as RUN_FINISHED."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.can_retry = status in NOT_DONE
        self.case_id: str | None = None  # With MESSAGE_IN_CASE: the case that already has the message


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

    async def run(self, run_id: str) -> dict:
        return await self._send(run_id, "GET", f"/runs/{run_id}")

    async def transfer(self, run_id: str, ref: str) -> dict:
        return await self._send(run_id, "GET", f"/runs/{run_id}/transfers/{ref}")

    async def account(self, run_id: str, account_id: str) -> dict:
        return await self._send(run_id, "GET", f"/runs/{run_id}/accounts/{account_id}")

    async def transfers_of(self, run_id: str, account_id: str) -> list[dict]:
        return (await self._send(run_id, "GET", f"/runs/{run_id}/accounts/{account_id}/transfers"))["transfers"]

    async def documents(self) -> list[dict]:
        """Every bank document in the library. It comes in pages."""
        documents, path = [], "/documents?limit=50"
        while path:
            page = await self._send(NO_RUN, "GET", path)
            documents += page["documents"]
            path = (page["next"] or "").removeprefix("/v1")
        return documents

    async def download(self, run_id: str, url: str) -> bytes:
        """A PDF, from the `url` that the city gave with it."""
        return (await self._request(run_id, "GET", url.removeprefix("/v1"))).content

    async def reply(self, run_id: str, message_id: str, text: str) -> None:
        await self._send(run_id, "POST", f"/runs/{run_id}/messages/{message_id}/reply", {"message": text})

    async def open_case(self, run_id: str, message_id: str) -> str:
        try:
            return (await self._send(run_id, "POST", f"/runs/{run_id}/cases", {"message_ids": [message_id]}))["case_id"]
        except CityError as error:
            if error.case_id:  # We opened it before a restart
                return error.case_id
            raise

    async def add_message(self, run_id: str, case_id: str, message_id: str) -> None:
        try:
            await self._send(run_id, "POST", f"/runs/{run_id}/cases/{case_id}/messages", {"message_id": message_id})
        except CityError as error:
            if error.case_id != case_id:
                raise

    async def start_action(self, run_id: str, case_id: str, request: dict, key: str) -> dict:
        path = f"/runs/{run_id}/cases/{case_id}/actions"
        return await self._send(run_id, "POST", path, request, {"Idempotency-Key": key})

    async def action(self, run_id: str, action_id: str) -> dict:
        return await self._send(run_id, "GET", f"/runs/{run_id}/actions/{action_id}")

    async def close_case(self, run_id: str, case_id: str, closing: dict) -> None:
        await self._send(run_id, "POST", f"/runs/{run_id}/cases/{case_id}/close", closing)

    async def _send(
        self, run_id: str, method: str, path: str, body: dict | None = None, headers: dict | None = None
    ) -> dict:
        return (await self._request(run_id, method, path, body, headers)).json()

    async def _request(
        self, run_id: str, method: str, path: str, body: dict | None = None, headers: dict | None = None
    ) -> httpx.Response:
        idempotent = method == "GET" or "Idempotency-Key" in (headers or {})
        for tries_left in reversed(range(TRIES)):
            await self._paces[run_id].wait()
            try:
                response = await self._http.request(method, path, json=body, headers=headers)
            except (httpx.TransportError, httpx.TimeoutException):
                if not (idempotent and tries_left):
                    raise
                await asyncio.sleep(TRIES - tries_left)
                continue
            if response.is_success:
                return response
            error = _read_error(response)
            if not (error.can_retry and tries_left):
                raise error
            await asyncio.sleep(TRIES - tries_left)
        raise AssertionError("unreachable")


def _read_error(response: httpx.Response) -> CityError:
    try:
        body = response.json()
        error = CityError(response.status_code, body["error"], body["message"])
        error.case_id = body.get("case_id")
        return error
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
