"""A private page for our team: every request, success rates, AI costs and how each run went.

It can't change our records. It keeps only its own copy of the request log and a snapshot of each run.
"""

import asyncio
import base64
import binascii
import logging
import os
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import asyncpg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi import Path as PathNumber
from fastapi.responses import FileResponse, JSONResponse

from privacy import hide_phones
from records import AI_JOBS, CALLS, CASES, COUNTS, LOG_COUNTS, PROBLEMS, STEPS, STORY, open_records
from requests_log import CITY, HEALTH, PORTAL, SIGN_IN, SUSPICIOUS, RequestLog
from runs import Runs

logger = logging.getLogger(__name__)

HERE = Path(__file__).parent
LINES = 200  # of the log in one answer. The page asks for older ones
AI, STEP = "AI calls", "Case steps"
EVER = 5_256_000  # minutes, so ten years
Minutes = Annotated[int, Query(ge=1, le=EVER)]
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
    kept = Path(os.environ["KEEP"]) / "team.db"
    app.state.log = RequestLog(Path(os.environ["REQUEST_LOG"]), kept)
    app.state.log.start()
    app.state.runs = Runs(app.state.records, app.state.log, kept)
    snapshots = asyncio.create_task(app.state.runs.keep_snapshots())
    yield
    snapshots.cancel()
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
    if not secrets.compare_digest(given, f"{os.environ.get('TEAM_USER') or 'team'}:{password}".encode()):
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
async def data(request: Request, minutes: Minutes = 60) -> dict[str, Any]:
    """Everything for the chosen time except the log, and the latest runs whatever the time."""
    records: asyncpg.Pool = request.app.state.records
    log: RequestLog = request.app.state.log
    since = time.time() - minutes * 60
    start = datetime.fromtimestamp(since, UTC)
    jobs = [dict(row) for row in await records.fetch(AI_JOBS, start)]
    summary = await asyncio.to_thread(log.summary, since)
    return hide_phones(
        {
            "now": time.time(),
            "rates": success_rates(summary, dict(await records.fetchrow(COUNTS, start)), jobs),
            "categories": summary["categories"] | await _our_lines(records, start),
            "runs": await request.app.state.runs.latest(),
            "jobs": jobs,
            "cases": [dict(row) for row in await records.fetch(CASES, start)],
            "problems": [dict(row) for row in await records.fetch(PROBLEMS, start)],
            "visitors": await asyncio.to_thread(log.busiest_visitors, since),
        }
    )


async def _our_lines(records: asyncpg.Pool, start: datetime) -> dict[str, int]:
    counts = await records.fetchrow(LOG_COUNTS, start)
    return {AI: counts["calls"], STEP: counts["steps"]}


@app.get("/log")
async def log_page(
    request: Request,
    minutes: Minutes = 60,
    category: Annotated[str, Query(max_length=30)] = "",
    words: Annotated[str, Query(max_length=100)] = "",
    problems: bool = False,
    before: float | None = None,
) -> dict[str, Any]:
    """The newest lines up to `before`. `older` is the next `before`, or empty at the end."""
    now = time.time()
    since, until = now - minutes * 60, min(before or now + 60, now + 60)
    # Without a choice, leave out the health checks, because they come all day
    wanted = [category] if category else [CITY, STEP, AI, PORTAL, SIGN_IN, SUSPICIOUS]
    visits = [one for one in (CITY, PORTAL, SIGN_IN, HEALTH, SUSPICIOUS) if one in wanted]
    words = words.strip().lower()
    found: list[dict[str, Any]] = []
    if visits:
        log: RequestLog = request.app.state.log
        found += await asyncio.to_thread(log.page, since, until, visits, words, problems, LINES + 1)
    span = (datetime.fromtimestamp(since, UTC), datetime.fromtimestamp(until, UTC))
    for name, query in ((AI, CALLS), (STEP, STEPS)):
        if name in wanted:
            rows = await request.app.state.records.fetch(query, *span, words, problems, LINES + 1)
            found += [dict(row) | {"category": name} for row in rows]
    lines, older = newest(found, LINES)
    return hide_phones({"lines": lines, "older": older})


def newest(found: list[dict[str, Any]], most: int) -> tuple[list[dict[str, Any]], float | None]:
    """The newest lines, and where the next page starts. Lines of one moment stay together, so none is lost."""
    found = sorted(found, key=lambda line: line["at"], reverse=True)
    if len(found) <= most:
        return found, None
    older = found[most]["at"]
    return [line for line in found if line["at"] > older] or found[:most], older


@app.get("/runs/{run_key}/snapshot")
async def snapshot(run_key: Annotated[int, PathNumber(ge=1, le=2**63 - 1)], request: Request) -> JSONResponse:
    """A file with everything about one run: its checks, cases, steps, freezes and messages."""
    found = await request.app.state.runs.snapshot(run_key)
    if not found:
        raise HTTPException(404, "There is no such run.")
    name = f"golden-hour-run-{run_key}.json"
    return JSONResponse(found, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/cases/{case_key}")
async def case_story(case_key: int, request: Request) -> list[dict[str, Any]]:
    rows = await request.app.state.records.fetch(STORY, case_key)
    if not rows:
        raise HTTPException(404, "There is nothing about this case.")
    return hide_phones([dict(row) for row in rows])


def success_rates(visits: dict[str, Any], counts: dict[str, int], jobs: list[dict]) -> list[dict[str, Any]]:
    """Each rate says what was good, out of how many. A rate of nothing stays empty instead of looking perfect."""
    events = visits["events"]
    calls = sum(job["calls"] for job in jobs)
    answered = calls - sum(job["failed"] for job in jobs)
    return [
        rate("Requests without a server error", visits["served"], visits["total"], "Refused visitors count as handled"),
        rate(
            "City events answered in 5 seconds",
            events["good"],
            events["total"],
            f"95% within {events['slow'] * 1000:.0f} ms" if events["slow"] is not None else "With the right key",
        ),
        rate("City events fully handled", counts["events_handled"], counts["events"], "The rest are waiting"),
        rate("AI calls answered", answered, calls, "When one fails, another model takes over"),
        rate("Freezes the banks accepted", counts["freezes_accepted"], counts["freezes_asked"], "First requests"),
        rate("Cases closed", counts["cases_closed"], counts["cases"], "Open ones are still in progress"),
    ]


def rate(name: str, good: int, total: int, note: str) -> dict[str, Any]:
    return {"name": name, "good": good, "total": total, "note": note}
