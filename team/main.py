"""A private page for our team: live logs, success rates, AI costs and how each case went. It changes nothing."""

import base64
import binascii
import logging
import os
import re
import secrets
import time
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import quantiles
from typing import Annotated, Any

import asyncpg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from records import AI_JOBS, CASES, COUNTS, NEW_CALLS, NEW_STEPS, PROBLEMS, STORY, open_records
from requests_log import RequestLog, Visit

logger = logging.getLogger(__name__)

HERE = Path(__file__).parent
EVENT_LIMIT = 5.0  # seconds. After this, the city sends the event again
FEED = 150
GAP = r"[ \t\xa0\-‐‑‒–—.()\u200b-\u200f\u202a-\u202e]{0,3}"
COUNTRY = rf"(?:\+|[0০]{{2}})?[8৮]{GAP}[8৮]{GAP}[0০]"
ABROAD = rf"{COUNTRY}(?:{GAP}[\dXx]){{8,11}}"
MOBILE = rf"[0০]{GAP}[1১]{GAP}[3-9৩-৯Xx](?:{GAP}[\dXx]){{8}}"
PHONE = re.compile(rf"(?<!\d)(?<!\d\.)(?:{ABROAD}|{MOBILE})(?!\d)")
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.records = await open_records(os.environ["DATABASE_URL"])
    app.state.log = RequestLog(Path(os.environ["REQUEST_LOG"]))
    app.state.log.start()
    app.state.started = secrets.token_hex(4)  # Tells the page to start again when we did
    yield
    await app.state.records.close()


def team_only(authorization: Annotated[str, Header()] = "") -> None:
    password = os.environ.get("TEAM_PASSWORD", "")
    if len(password) < 16:
        raise HTTPException(503, "Set a TEAM_PASSWORD of at least 16 characters in deploy/.env first.")
    try:
        given = base64.b64decode(authorization.removeprefix("Basic "), validate=True)
    except (binascii.Error, ValueError):
        given = b""
    # The password is long and random, so a fast comparison is safe, and guessing can't tire the server
    if not secrets.compare_digest(given, f"team:{password}".encode()):
        raise HTTPException(401, "For the team only.", {"WWW-Authenticate": 'Basic realm="Golden Hour team"'})


app = FastAPI(lifespan=lifespan, dependencies=[Depends(team_only)], docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def add_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(HEADERS)
    return response


@app.exception_handler(asyncpg.PostgresError)
@app.exception_handler(OSError)
async def records_away(_: Request, error: Exception) -> JSONResponse:
    logger.warning("Can't read the records: %s", type(error).__name__)
    return JSONResponse({"detail": "The records can't be read right now."}, 503)


@app.get("/")
async def page() -> FileResponse:
    return FileResponse(HERE / "page.html")


@app.get("/page.js")
async def script() -> FileResponse:
    return FileResponse(HERE / "page.js", media_type="text/javascript")


@app.get("/data")
async def data(
    request: Request,
    minutes: Annotated[int, Query(ge=1, le=10_080)] = 60,
    visit: Annotated[int, Query(ge=0)] = 0,
    call: Annotated[int, Query(ge=0)] = 0,
    step: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    """Everything for the chosen time, and what is new in the live log since the last time the page asked."""
    records: asyncpg.Pool = request.app.state.records
    since = time.time() - minutes * 60
    start = datetime.fromtimestamp(since, UTC)
    visits = request.app.state.log.since(since)
    jobs = [dict(row) for row in await records.fetch(AI_JOBS, start)]
    return hide_phones(
        {
            "started": request.app.state.started,
            "now": time.time(),
            "rates": success_rates(visits, dict(await records.fetchrow(COUNTS, start)), jobs),
            "jobs": jobs,
            "cases": [dict(row) for row in await records.fetch(CASES, start)],
            "problems": [dict(row) for row in await records.fetch(PROBLEMS, start)],
            "visitors": busiest_visitors(visits),
            "visits": [asdict(one) for one in visits if one.number > visit][-FEED:],
            "calls": [dict(row) for row in await records.fetch(NEW_CALLS, call, FEED)],
            "steps": [dict(row) for row in await records.fetch(NEW_STEPS, step, FEED)],
        }
    )


@app.get("/cases/{case_key}")
async def case_story(case_key: int, request: Request) -> list[dict[str, Any]]:
    rows = await request.app.state.records.fetch(STORY, case_key)
    if not rows:
        raise HTTPException(404, "There is nothing about this case.")
    return hide_phones([dict(row) for row in rows])


def success_rates(visits: list[Visit], counts: dict[str, int], jobs: list[dict]) -> list[dict[str, Any]]:
    """Each rate says what was good, out of how many. A rate of nothing stays empty instead of looking perfect."""
    honest = [one for one in visits if one.path.split("?")[0] == "/events" and (one.status == 200 or one.status >= 500)]
    in_time = [one for one in honest if one.status == 200 and one.seconds < EVENT_LIMIT]
    slow = quantiles([one.seconds for one in honest], n=20)[-1] if len(honest) > 1 else None
    calls = sum(job["calls"] for job in jobs)
    answered = calls - sum(job["failed"] for job in jobs)
    served = sum(one.status < 500 for one in visits)
    return [
        rate("Requests without a server error", served, len(visits), "Refused visitors count as handled"),
        rate(
            "City events answered in 5 seconds",
            len(in_time),
            len(honest),
            f"95% within {slow * 1000:.0f} ms" if slow is not None else "With the right key",
        ),
        rate("City events fully handled", counts["events_handled"], counts["events"], "The rest are waiting"),
        rate("AI calls answered", answered, calls, "When one fails, another model takes over"),
        rate("Freezes the banks accepted", counts["freezes_accepted"], counts["freezes_asked"], "First requests"),
        rate("Cases closed", counts["cases_closed"], counts["cases"], "Open ones are still in progress"),
    ]


def rate(name: str, good: int, total: int, note: str) -> dict[str, Any]:
    return {"name": name, "good": good, "total": total, "note": note}


def busiest_visitors(visits: list[Visit]) -> list[dict[str, Any]]:
    by_address: dict[str, list[Visit]] = {}
    for one in visits:
        by_address.setdefault(one.address, []).append(one)
    rows = [
        {
            "address": address,
            "place": theirs[-1].place,
            "requests": len(theirs),
            "refused": sum(400 <= one.status < 500 for one in theirs),
            "mostly": Counter(one.action for one in theirs).most_common(1)[0][0],
            "last": theirs[-1].at,
        }
        for address, theirs in by_address.items()
    ]
    return sorted(rows, key=lambda row: row["requests"], reverse=True)[:30]


def hide_phones(value: Any) -> Any:
    if isinstance(value, str):
        return PHONE.sub("[phone hidden]", value)
    if isinstance(value, dict):
        return {key: hide_phones(one) for key, one in value.items()}
    if isinstance(value, list):
        return [hide_phones(one) for one in value]
    return value
