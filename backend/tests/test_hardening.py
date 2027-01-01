"""Security hardening checks for validation errors, caching, and sign-in throttling."""

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request

from app.main import app
from app.portal import banks, floods


async def test_validation_errors_never_echo_passwords_or_event_inputs(monkeypatch):
    monkeypatch.setattr(app.state, "settings", SimpleNamespace(city_key="test-city-key"), raising=False)
    monkeypatch.setattr(app.state, "db", None, raising=False)
    secret_password = "super-secret-password-" + "x" * 220

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        for path, body in (
            ("/api/sign-in", {"email": "officer@bcb.test", "password": secret_password}),
            ("/api/sign-up", {"email": "officer@bcb.test", "password": secret_password, "bank": "BCB"}),
        ):
            response = await client.post(path, json=body)
            assert response.status_code == 422
            assert secret_password not in response.text
            for item in response.json()["detail"]:
                assert "input" not in item
                assert "ctx" not in item

        bad_event = await client.post(
            "/events",
            headers={"Authorization": "Bearer test-city-key"},
            json={"run_id": "R-1", "n": "not-a-number", "kind": "MESSAGE", "at": "2027-01-01T00:00:00Z"},
        )
        assert bad_event.status_code == 422
        assert "not-a-number" not in bad_event.text
        for item in bad_event.json()["detail"]:
            assert "input" not in item
            assert "ctx" not in item


def test_email_flood_stops_repeated_guesses_even_across_ips(monkeypatch):
    monkeypatch.setattr(floods, "_email_limit", floods.TryLimit(most=3, window=60))
    for _ in range(3):
        floods.not_an_email_flood("Victim@BCB.test ")
    with pytest.raises(HTTPException) as refused:
        floods.not_an_email_flood("victim@bcb.test")
    assert refused.value.status_code == 429
    assert refused.value.headers["Retry-After"] == "60"
    floods.not_an_email_flood("other@bcb.test")
    floods.clear_email_flood("victim@bcb.test")
    floods.not_an_email_flood("victim@bcb.test")


def test_client_address_uses_rightmost_forwarded_hop_or_peer_host():
    forwarded = Request(
        {"type": "http", "headers": [(b"x-forwarded-for", b"1.2.3.4, 198.51.100.9")], "app": FastAPI()}
    )
    assert floods._client_address(forwarded) == "198.51.100.9"
    direct = Request({"type": "http", "headers": [], "client": ("192.0.2.10", 54321), "app": FastAPI()})
    assert floods._client_address(direct) == "192.0.2.10"
    loopback = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 54321), "app": FastAPI()})
    assert floods._client_address(loopback) is None


async def test_bank_names_caches_and_deduplicates_concurrent_queries(monkeypatch):
    banks.clear_bank_names_cache()
    calls = 0

    class FakeDB:
        async def fetch(self, _query: str):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.01)
            return [{"bank": "BCB", "name": "Byte City Bank"}, {"bank": "SKY", "name": "Skyline Bank"}]

    db = FakeDB()
    results = await asyncio.gather(*(banks.bank_names(db) for _ in range(10)))
    assert calls == 1
    assert all(r == {"BCB": "Byte City Bank", "SKY": "Skyline Bank"} for r in results)

    # Mutating a returned copy must not corrupt the cached value.
    results[0]["FAKE"] = "Injected"
    assert "FAKE" not in await banks.bank_names(db)
    assert calls == 1

    # Expiring the TTL triggers a refresh.
    monkeypatch.setattr(banks, "_bank_names_cache", (id(db), 0.0, {"BCB": "Old"}))
    refreshed = await banks.bank_names(db)
    assert calls == 2
    assert refreshed == {"BCB": "Byte City Bank", "SKY": "Skyline Bank"}
    banks.clear_bank_names_cache()


async def test_get_api_banks_returns_cache_header_and_reuses_cache(monkeypatch):
    banks.clear_bank_names_cache()
    calls = 0

    class FakeDB:
        async def fetch(self, _query: str):
            nonlocal calls
            calls += 1
            return [{"bank": "BCB", "name": "Byte City Bank"}]

    monkeypatch.setattr(app.state, "db", FakeDB(), raising=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        first = await client.get("/api/banks")
        second = await client.get("/api/banks")
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == {"BCB": "Byte City Bank"}
    assert second.json() == {"BCB": "Byte City Bank"}
    assert first.headers["cache-control"] == f"public, max-age={int(banks.BANK_NAMES_TTL)}"
    assert calls == 1
    banks.clear_bank_names_cache()


def test_global_flood_stops_rotating_ip_bursts(monkeypatch):
    monkeypatch.setattr(floods, "_limit", floods.TryLimit(most=15, window=60))
    monkeypatch.setattr(floods, "_global_limit", floods.TryLimit(most=4, window=60))
    for i in range(4):
        req = Request({"type": "http", "headers": [(b"x-forwarded-for", f"198.51.100.{i}".encode())], "app": FastAPI()})
        floods.not_a_flood(req)
    with pytest.raises(HTTPException) as refused:
        req = Request({"type": "http", "headers": [(b"x-forwarded-for", b"198.51.100.99")], "app": FastAPI()})
        floods.not_a_flood(req)
    assert refused.value.status_code == 429
    assert refused.value.headers["Retry-After"] == "60"


async def test_email_rejects_html_and_unicode_bidi_controls(monkeypatch):
    monkeypatch.setattr(app.state, "db", None, raising=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        for bad_email in (
            "\u202e<script>alert(1)</script>@x.test",
            "<img src=x>@bcb.test",
            "user@localhost",
            "user\x00@bcb.test",
        ):
            r = await client.post(
                "/api/sign-up",
                json={"email": bad_email, "password": "StrongPassword123!", "bank": "BCB"},
            )
            assert r.status_code == 422


async def test_events_rejects_out_of_range_n_and_strips_nul_bytes(monkeypatch):
    received: list[dict] = []

    class FakeIntake:
        async def receive(self, payload: dict) -> None:
            received.append(payload)

    monkeypatch.setattr(app.state, "settings", SimpleNamespace(city_key="test-city-key"), raising=False)
    monkeypatch.setattr(app.state, "intake", FakeIntake(), raising=False)
    headers = {"Authorization": "Bearer test-city-key"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        for bad in (
            {"run_id": "R-1", "n": -1, "kind": "MESSAGE", "at": "2027-01-01T00:00:00Z"},
            {"run_id": "R-1", "n": 2**31, "kind": "MESSAGE", "at": "2027-01-01T00:00:00Z"},
            {"run_id": "", "n": 1, "kind": "MESSAGE", "at": "2027-01-01T00:00:00Z"},
        ):
            r = await client.post("/events", headers=headers, json=bad)
            assert r.status_code == 422

        ok = await client.post(
            "/events",
            headers=headers,
            json={"run_id": "R-1", "n": 1, "kind": "MESSAGE", "at": "2027-01-01T00:00:00Z", "text": "hi\x00there"},
        )
        assert ok.status_code == 200
        assert received == [
            {"run_id": "R-1", "n": 1, "kind": "MESSAGE", "at": "2027-01-01T00:00:00Z", "text": "hithere"}
        ]


def test_plain_text_strips_nul_bytes_and_rejects_blank():
    from app.portal.api import NoticeForm

    form = NoticeForm(title="Hello\x00World", body="Line\x001")
    assert form.title == "HelloWorld"
    assert form.body == "Line1"
    with pytest.raises(ValueError):
        NoticeForm(title="\x00   \u00a0", body="ok")


async def test_two_tier_spray_blocks_fake_emails_without_locking_out_valid_judge(db, monkeypatch):
    from app.portal import accounts
    from app.portal.setup import prepare_portal

    monkeypatch.setenv("ADMIN_EMAIL", "judge-admin@goldenhour.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "valid-judge-password-123")
    await prepare_portal(db)
    monkeypatch.setattr(app.state, "db", db, raising=False)
    monkeypatch.setattr(floods, "MOST_TRIES", 3)
    monkeypatch.setattr(floods, "MOST_GLOBAL_TRIES", 10)
    monkeypatch.setattr(floods, "MOST_EMAIL_UNDER_SPRAY", 2)
    monkeypatch.setattr(floods, "_spray_ip", floods.TryLimit(most=3, window=30))
    monkeypatch.setattr(floods, "_spray_global", floods.TryLimit(most=10, window=30))
    monkeypatch.setattr(floods, "_email_limit", floods.TryLimit(most=10, window=60))

    shared_ip = {"X-Forwarded-For": "203.0.113.42"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        # 1. Valid logins from the shared IP are refunded and never trigger spray mode.
        for _ in range(5):
            ok = await client.post(
                "/api/sign-in",
                headers=shared_ip,
                json={"email": "judge-admin@goldenhour.test", "password": "valid-judge-password-123"},
            )
            assert ok.status_code == 204

        # 2. Password spraying distinct fake emails trips IP spray mode after 3 tries -> 429.
        for i in range(3):
            r = await client.post(
                "/api/sign-in",
                headers=shared_ip,
                json={"email": f"spray{i}@bcb.test", "password": "wrongpassword123"},
            )
            assert r.status_code == 401
        blocked = await client.post(
            "/api/sign-in",
            headers=shared_ip,
            json={"email": "spray99@bcb.test", "password": "wrongpassword123"},
        )
        assert blocked.status_code == 429

        # 3. Judge B on the EXACT same shared IP still signs in cleanly with valid credentials!
        judge_b = await client.post(
            "/api/sign-in",
            headers=shared_ip,
            json={"email": "judge-admin@goldenhour.test", "password": "valid-judge-password-123"},
        )
        assert judge_b.status_code == 204

        # 4. Guessing wrong passwords on a real account during spray caps at MOST_EMAIL_UNDER_SPRAY (2).
        for _ in range(2):
            bad = await client.post(
                "/api/sign-in",
                headers=shared_ip,
                json={"email": "judge-admin@goldenhour.test", "password": "wrongpassword123"},
            )
            assert bad.status_code == 401
        locked = await client.post(
            "/api/sign-in",
            headers=shared_ip,
            json={"email": "judge-admin@goldenhour.test", "password": "wrongpassword123"},
        )
        assert locked.status_code == 429

    assert accounts.UNKNOWN_USER is not None


async def test_malformed_lifecycle_events_return_422_and_health_checks_db_and_worker(monkeypatch):
    monkeypatch.setattr(app.state, "settings", SimpleNamespace(city_key="test-city-key"), raising=False)
    headers = {"Authorization": "Bearer test-city-key"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        for bad in (
            {"run_id": "R-1", "n": 1, "kind": "RUN_STARTED", "at": "2027-01-01T00:00:00Z"},
            {"run_id": "R-1", "n": 1, "kind": "BANK_JOINED", "at": "2027-01-01T00:00:00Z", "bank": "BCB"},
            {"run_id": "R-1", "n": 1, "kind": "MESSAGE", "at": "not-a-timestamp"},
        ):
            r = await client.post("/events", headers=headers, json=bad)
            assert r.status_code == 422

        class BrokenDB:
            async def fetchval(self, _sql: str):
                raise RuntimeError("db down")

        monkeypatch.setitem(app.state._state, "db", BrokenDB())
        monkeypatch.setitem(app.state._state, "worker_task", None)
        assert (await client.get("/health")).status_code == 503

        done_task = asyncio.create_task(asyncio.sleep(0))
        await done_task
        monkeypatch.setitem(app.state._state, "db", None)
        monkeypatch.setitem(app.state._state, "worker_task", done_task)
        assert (await client.get("/health")).status_code == 503


def test_load_settings_rejects_empty_required_env_vars(monkeypatch):
    from app import settings

    monkeypatch.setattr(settings, "load_dotenv", lambda: None)
    for key, val in {
        "CITY_URL": "http://city.test",
        "CITY_KEY": "   ",
        "DATABASE_URL": "postgresql://localhost/db",
        "GEMINI_API_KEY": "key",
    }.items():
        monkeypatch.setenv(key, val)
    monkeypatch.delenv("MODAL_MODEL_URL", raising=False)
    with pytest.raises(ValueError, match="CITY_KEY"):
        settings.load_settings()

    monkeypatch.setenv("CITY_KEY", "valid-key")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        settings.load_settings()


def test_worker_extends_retries_for_out_of_order_lookup_errors():
    from app.engine.store import Event
    from app.engine.worker import _retry_after

    ev = Event(run_key=1, run_id="R-1", n=2, kind="MESSAGE", payload={}, attempts=6)
    assert _retry_after(ev, LookupError("The run isn't running")) == 10.0
    assert _retry_after(ev, RuntimeError("boom")) is None


async def test_casefile_result_of_times_out_when_action_never_resolves():
    from datetime import UTC, datetime, timedelta

    from app.cases.casefile import CaseFile
    from app.engine.clock import Clock
    from app.engine.signals import Signals
    from app.engine.store import RunningRun

    now = datetime(2027, 1, 1, 23, 0, tzinfo=UTC)
    clock = Clock()
    clock.set(1, now, seconds_per_minute=1)
    run = RunningRun(run_key=1, run_id="R-1", ends_at=now + timedelta(seconds=10), seconds_per_minute=1)

    class NeverReadyCity:
        async def action(self, _run_id: str, _action_id: str) -> dict:
            return {"result": None}

    tools = SimpleNamespace(db=None, city=NeverReadyCity(), clock=clock, signals=Signals())
    case = CaseFile(tools, run, case_key=1, case_id="K-1")

    async def no_event(*_args, **_kwargs):
        return None

    case._event = no_event  # type: ignore[method-assign]
    with pytest.raises(TimeoutError, match="A-1"):
        await case._result_of("A-1", now)


async def test_desk_retries_failed_case_work_until_it_completes(monkeypatch):
    from app.cases import desk as desk_mod

    attempts = 0

    class FlakyWorker:
        def __init__(self, _case):
            pass

        async def work(self) -> None:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise ConnectionError("transient city glitch")

    class OpenDB:
        async def fetchval(self, _sql: str, *_args):
            return True

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(desk_mod, "WORKERS", {"THEFT": FlakyWorker})
    monkeypatch.setattr(desk_mod.asyncio, "sleep", no_sleep)
    desk = desk_mod.Desk(SimpleNamespace(db=OpenDB()))
    fake_case = SimpleNamespace(key=42, id="K-42", minutes_left=10.0)
    desk._start(fake_case, "THEFT")
    await asyncio.gather(*list(desk._work))
    assert attempts == 3


async def test_correction_verdict_requires_assess_step_with_pattern_and_hides_unopenable_outcome(db):
    from app.portal import corrections as portal_corrections
    from app.portal import money_map
    from app.portal.setup import prepare_portal

    await prepare_portal(db)
    await db.execute("truncate portal_users restart identity cascade")
    user_key = await db.fetchval(
        """insert into portal_users (email, password_hash, role, bank, approved_at)
           values ('guard@bcb.test', 'x:y', 'OFFICER', 'BCB', now()) returning user_key"""
    )
    run_key = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-G') returning run_key")
    c_bcb = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, stolen_amount, outcome, opened_at)
           values ($1, 'C-1', 'BCB', 'U1', 'THEFT', 20000, 'RECOVERED', '2027-01-01T10:00:00Z') returning case_key""",
        run_key,
    )
    c_sky = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, stolen_amount, outcome, opened_at)
           values ($1, 'C-2', 'SKY', 'U2', 'THEFT', 20000, 'LOST', '2027-01-01T10:01:00Z') returning case_key""",
        run_key,
    )
    freeze_step = await db.fetchval(
        """insert into steps (run_key, case_key, at, kind, summary)
           values ($1, $2, '2027-01-01T10:02:00Z', 'FREEZE', 'Froze NB-1') returning step_key""",
        run_key,
        c_bcb,
    )
    with pytest.raises(ValueError):
        await portal_corrections.add_correction(
            db, bank="BCB", user_key=user_key, case_key=c_bcb, step_key=freeze_step, why="bad", should_be="HONEST"
        )
    # Free-text note (should_be=None) is still allowed on any visible step.
    note = await portal_corrections.add_correction(
        db, bank="BCB", user_key=user_key, case_key=c_bcb, step_key=freeze_step, why="note only", should_be=None
    )
    assert note is not None and note.should_be is None

    # Linked third-party case with can_open=False hides outcome.
    await db.execute(
        """insert into movements (case_key, ref, at, amount, from_account, to_account, to_bank)
           values ($1, 'TX-1', '2027-01-01T10:01:00Z', 20000, 'BC-1', 'NB-9', 'NEON'),
                  ($2, 'TX-2', '2027-01-01T10:02:00Z', 20000, 'SK-1', 'NB-9', 'NEON')""",
        c_bcb,
        c_sky,
    )
    await db.execute(
        """insert into steps (run_key, case_key, at, kind, summary, result, evidence)
           values ($1, $2, '2027-01-01T10:03:00Z', 'ASSESS', 'NB-9', 'CRIMINAL (score 4)', array['TX-1', 'NB-9'])""",
        run_key,
        c_bcb,
    )
    linked = await money_map.linked_cases_for(db, c_bcb, "BCB")
    assert len(linked) == 1
    assert linked[0].can_open is False
    assert linked[0].outcome is None
