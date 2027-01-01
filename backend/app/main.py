"""Starts the service and connects its parts."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.cases.casefile import Tools
from app.cases.desk import Desk
from app.db.pool import open_pool
from app.engine.api import router as event_api
from app.engine.city import City
from app.engine.clock import Clock
from app.engine.intake import Intake
from app.engine.signals import Signals
from app.engine.store import Event
from app.engine.worker import Worker
from app.llm.advisor import Advisor
from app.llm.client import open_llm
from app.log_privacy import keep_logs_private
from app.portal.api import router as portal_api
from app.portal.evidence import EvidenceRoom
from app.portal.setup import prepare_portal
from app.rules.documents import load_library
from app.rules.finder import open_rule_book
from app.settings import load_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
keep_logs_private()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    keep_logs_private()
    settings = load_settings()
    db = await open_pool(settings.database_url)
    await prepare_portal(db)
    city = City(settings.city_url, settings.city_key)
    llm = await open_llm(db, settings.gemini_key, spare=settings.spare_model)
    advisor = Advisor(db, settings.gemini_key)
    rules = await open_rule_book(db, llm, city)
    signals = Signals()
    desk = Desk(Tools(db, city, llm, advisor, Clock(), signals, rules))

    async def connect_bank(event: Event) -> None:
        await city.connect_bank(event.run_id, event.payload["bank"], event.payload["token"])

    worker = Worker(
        db,
        {
            "BANK_JOINED": connect_bank,
            "MESSAGE": desk.on_message,
            "RULE_CHANGE": desk.on_rule_change,
            "FREEZE_LAPSED": desk.on_freeze_lapsed,
        },
    )
    intake = Intake(db, city, worker, signals, settings.city_url)

    async def start_worker() -> None:
        try:
            await intake.catch_up_all()
            await desk.resume()
        except Exception:
            logging.getLogger(__name__).exception("Startup recovery failed")
        await worker.run()

    async def load_docs() -> None:
        try:
            await load_library(db, city, llm)
        except Exception:
            logging.getLogger(__name__).exception("Library loading failed")

    app.state.settings = settings
    app.state.db = db
    app.state.intake = intake
    app.state.evidence = evidence = EvidenceRoom(db, city, settings.city_url)

    worker_task = asyncio.create_task(start_worker())
    app.state.worker_task = worker_task
    background = [
        worker_task,
        asyncio.create_task(load_docs()),
        asyncio.create_task(evidence.keep_copies()),
    ]
    yield
    for task in background:
        task.cancel()
    await asyncio.gather(*background, return_exceptions=True)
    await intake.stop()
    await worker.stop()
    await desk.stop()
    await llm.close()
    await advisor.close()
    await city.close()
    await db.close()


async def _hide_validation_input(_request: Request, error: RequestValidationError) -> JSONResponse:
    """Never echo submitted values (like passwords or keys) back in a 422 response."""
    cleaned = [{k: v for k, v in item.items() if k not in ("input", "ctx")} for item in error.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(cleaned)})


app = FastAPI(title="Golden Hour", lifespan=lifespan)
app.add_exception_handler(RequestValidationError, _hide_validation_input)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
    return response


app.include_router(event_api)
app.include_router(portal_api)


@app.get("/health")
async def health() -> JSONResponse:
    db = getattr(app.state, "db", None)
    worker_task = getattr(app.state, "worker_task", None)
    if worker_task is not None and worker_task.done():
        return JSONResponse(status_code=503, content={"status": "unhealthy", "detail": "worker stopped"})
    if db is not None:
        try:
            async with asyncio.timeout(2.0):
                await db.fetchval("select 1")
        except Exception:
            return JSONResponse(status_code=503, content={"status": "unhealthy", "detail": "database unavailable"})
    return JSONResponse(status_code=200, content={"status": "ok"})
