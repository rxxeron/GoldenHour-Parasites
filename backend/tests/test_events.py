"""What must hold when events repeat, go missing or fail."""

import asyncio
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from app.engine import store
from app.engine.api import router
from app.engine.city import CityError
from app.engine.intake import Intake
from app.engine.signals import Signals
from app.engine.worker import Worker

CITY = "http://city.test"
KEY = "test-key"


def event(n: int, kind: str, **fields) -> dict:
    return {"run_id": "R-1", "n": n, "kind": kind, "at": "2027-01-01T23:10:00+06:00", **fields}


def bank_joined(n: int, token: str = "token-1") -> dict:
    return event(n, "BANK_JOINED", bank="BCB", name="Byte City Bank", token=token)


class FakeCity:
    def __init__(self, inbox: list[dict]):
        self._inbox = inbox

    async def events_after(self, run_id: str, n: int) -> list[dict]:
        return [stored for stored in self._inbox if stored["n"] > n]


async def handle_until_done(db, handler) -> None:
    """Run the worker until no event is left."""
    worker = asyncio.create_task(Worker(db, {"MESSAGE": handler}).run())
    async with asyncio.timeout(10):
        while await db.fetchval("select count(*) from events where handled_at is null"):
            await asyncio.sleep(0.05)
    worker.cancel()


async def test_an_event_that_arrives_twice_is_saved_once(db):
    _, first = await store.save_event(db, CITY, bank_joined(1))
    _, second = await store.save_event(db, CITY, bank_joined(1))
    assert (first, second) == (True, False)


async def test_the_same_event_twice_at_once_opens_one_run(db):
    results = await asyncio.gather(*(store.save_event(db, CITY, bank_joined(1)) for _ in range(5)))
    assert sum(is_new for _, is_new in results) == 1
    assert await db.fetchval("select count(*) from runs") == 1


async def test_a_new_run_with_an_old_id_is_kept_apart(db):
    old, _ = await store.save_event(db, CITY, bank_joined(1, token="old"))
    new, _ = await store.save_event(db, CITY, bank_joined(1, token="new"))
    later, _ = await store.save_event(db, CITY, event(2, "MESSAGE", id="MSG-1"))
    assert new != old
    assert later == new
    assert await store.open_runs(db, CITY) == [new]


async def test_missed_events_are_fetched(db):
    sent = [bank_joined(1), event(2, "MESSAGE", id="MSG-1"), event(3, "MESSAGE", id="MSG-2")]
    intake = Intake(db, FakeCity(sent), Worker(db, {}), Signals(), CITY)
    await intake.receive(sent[0])
    await intake.receive(sent[2])
    async with asyncio.timeout(5):
        while await db.fetchval("select count(*) from events") < 3:
            await asyncio.sleep(0.05)
    assert [row["n"] for row in await db.fetch("select n from events order by n")] == [1, 2, 3]


async def test_a_failed_event_is_tried_again(db):
    await store.save_event(db, CITY, event(1, "MESSAGE", id="MSG-1"))
    attempts = []

    async def fail_once(waiting: store.Event) -> None:
        attempts.append(waiting.n)
        if len(attempts) == 1:
            raise ConnectionError("the city is away")

    await handle_until_done(db, fail_once)
    assert attempts == [1, 1]


async def test_a_refused_event_is_not_tried_again(db):
    await store.save_event(db, CITY, event(1, "MESSAGE", id="MSG-1"))
    attempts = []

    async def refuse(waiting: store.Event) -> None:
        attempts.append(waiting.n)
        raise CityError(409, "RUN_FINISHED", "This run has ended.")

    await handle_until_done(db, refuse)
    assert attempts == [1]
    assert await db.fetchval("select error from events") == "RUN_FINISHED: This run has ended."


async def test_only_the_city_can_send_events(db):
    app = FastAPI()
    app.include_router(router)
    app.state.settings = SimpleNamespace(city_key=KEY)
    app.state.intake = Intake(db, FakeCity([]), Worker(db, {}), Signals(), CITY)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        right = {"Authorization": f"Bearer {KEY}"}
        assert (await client.post("/events", json=bank_joined(1))).status_code == 401
        assert (await client.post("/events", json=event(0, "CONNECTION_CHECK"), headers=right)).status_code == 200
        assert await db.fetchval("select count(*) from events") == 0
        assert (await client.post("/events", json=bank_joined(1), headers=right)).status_code == 200
        assert await db.fetchval("select count(*) from events") == 1


async def test_a_start_with_the_speed_as_a_decimal_is_accepted(db):
    """The city sends 9.0, not 9. Refusing it would start every run late."""
    app = FastAPI()
    app.include_router(router)
    app.state.settings = SimpleNamespace(city_key=KEY)
    app.state.intake = Intake(db, FakeCity([]), Worker(db, {}), Signals(), CITY)
    hours = {"starts_at": "2027-01-01T22:50:00+06:00", "ends_at": "2027-01-01T23:55:00+06:00"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        right = {"Authorization": f"Bearer {KEY}"}
        for n, speed, status in ((1, 0.0, 422), (2, 4.5, 422), (3, 9.0, 200)):
            start = event(n, "RUN_STARTED", **hours, seconds_per_minute=speed)
            assert (await client.post("/events", json=start, headers=right)).status_code == status
    run = await db.fetchrow("select status, seconds_per_minute from runs")
    assert dict(run) == {"status": "RUNNING", "seconds_per_minute": 9}
