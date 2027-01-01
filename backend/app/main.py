"""Starts the service and connects its parts."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.cases.messages import answer_message
from app.db.pool import open_pool
from app.engine.api import router as event_api
from app.engine.city import City
from app.engine.intake import Intake
from app.engine.store import Event
from app.engine.worker import Worker
from app.portal.api import router as portal_api
from app.portal.setup import prepare_portal
from app.settings import load_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    db = await open_pool(settings.database_url)
    await prepare_portal(db)
    city = City(settings.city_url, settings.city_key)

    async def connect_bank(event: Event) -> None:
        await city.connect_bank(event.run_id, event.payload["bank"], event.payload["token"])

    async def handle_message(event: Event) -> None:
        await answer_message(db, city, event)

    worker = Worker(db, {"BANK_JOINED": connect_bank, "MESSAGE": handle_message})
    intake = Intake(db, city, worker, settings.city_url)
    app.state.settings = settings
    app.state.db = db
    app.state.intake = intake

    background = [asyncio.create_task(worker.run()), asyncio.create_task(intake.catch_up_all())]
    yield
    for task in background:
        task.cancel()
    await asyncio.gather(*background, return_exceptions=True)
    await city.close()
    await db.close()


app = FastAPI(title="Golden Hour", lifespan=lifespan)
app.include_router(event_api)
app.include_router(portal_api)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
