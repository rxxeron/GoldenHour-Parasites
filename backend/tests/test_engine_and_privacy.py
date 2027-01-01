"""Unit tests for portal privacy/passwords and engine clock/signals/ledger/city helpers."""

import asyncio
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest

from app.engine import city as city_mod
from app.engine import clock as clock_mod
from app.engine.city import City, CityError
from app.engine.clock import Clock
from app.engine.ledger import CASH, Account, Freeze, Ledger
from app.engine.signals import Signals
from app.portal import passwords
from app.portal.money_map import LinkedCase, LinkedCluster
from app.portal.privacy import Privacy

NAMES = {
    "BCB": "Byte City Bank",
    "DOEL": "Doel Wallet",
    "NEON": "Neon Bank",
    "OHB": "Old Harbour Bank",
    "SKY": "Skyline Bank",
}
T0 = datetime.fromisoformat("2027-01-01T22:00:00+06:00")


# --- Privacy ---


def test_privacy_hides_other_bank_accounts_but_keeps_own_and_document_ids():
    privacy = Privacy("BCB", NAMES)
    text = "Moved from BC-1029 to NB-4471 at NEON and DW-0090, under BC-M04 and NB-C14."
    masked = privacy.hide_accounts(text)
    assert masked == (
        "Moved from BC-1029 to an account at Neon Bank and an account at Doel Wallet, under BC-M04 and NB-C14."
    )
    assert privacy.hide_accounts(None) is None


@pytest.mark.parametrize("kind", ["MESSAGE", "ANSWER", "REPLY", "CLOSE"])
def test_privacy_step_redacts_callers_words_for_freeze_bank_only(kind: str):
    privacy = Privacy("NEON", NAMES)
    raw = {
        "kind": kind,
        "summary": "From BC-1029 to NB-4471",
        "result": "Secret caller text with OH-1234",
        "reason": "Internal reason mentioning SK-9999",
        "unsure": "Check DW-0001 and NB-4471",
        "evidence": ["TX-1", "BC-1029", "NB-4471", "NB-C14"],
    }

    foreign = privacy.step(dict(raw), is_home=False)
    assert foreign["result"] is None
    if kind in ("MESSAGE", "CLOSE"):
        assert foreign["reason"] is None
    else:
        assert foreign["reason"] == "Internal reason mentioning an account at Skyline Bank"
    assert foreign["summary"] == "From an account at Byte City Bank to NB-4471"
    assert foreign["unsure"] == "Check an account at Doel Wallet and NB-4471"
    assert foreign["evidence"] == ["TX-1", "an account at Byte City Bank", "NB-4471", "NB-C14"]

    home = privacy.step(dict(raw), is_home=True)
    assert home["result"] == "Secret caller text with an account at Old Harbour Bank"
    assert home["reason"] == "Internal reason mentioning an account at Skyline Bank"


def test_privacy_keeps_non_caller_step_fields_for_freeze_bank():
    privacy = Privacy("NEON", NAMES)
    step = {
        "kind": "FREEZE",
        "summary": "Froze NB-4471 from BC-1029",
        "result": "ACCEPTED",
        "reason": "Traced from BC-1029",
        "unsure": None,
        "evidence": ["BC-1029", "NB-4471"],
    }
    cleaned = privacy.step(step, is_home=False)
    assert cleaned["result"] == "ACCEPTED"
    assert cleaned["reason"] == "Traced from an account at Byte City Bank"
    assert cleaned["evidence"] == ["an account at Byte City Bank", "NB-4471"]


def test_privacy_masks_linked_cases_and_clusters():
    privacy = Privacy("BCB", NAMES)
    linked = LinkedCase(
        case_key=1,
        case_id="K-1",
        run_id="R-1",
        bank="BCB",
        stolen_amount=50_000,
        outcome=None,
        opened_at=T0,
        shared_accounts=["BC-2207", "NB-4471"],
        can_open=True,
    )
    cluster = LinkedCluster(run_id="R-1", account_id="NB-4471", bank="NEON", cases=[linked])

    masked_cluster = privacy.cluster(cluster)
    assert masked_cluster.account_id == "an account at Neon Bank"
    assert masked_cluster.cases[0].shared_accounts == ["BC-2207", "an account at Neon Bank"]


# --- Passwords ---


async def test_password_hashing_uses_unique_salts_and_verifies_correctly():
    first = await passwords.hash_password("correct horse battery")
    second = await passwords.hash_password("correct horse battery")
    assert first != second
    assert await passwords.is_right_password("correct horse battery", first)
    assert await passwords.is_right_password("correct horse battery", second)
    assert not await passwords.is_right_password("Correct Horse Battery", first)
    assert not await passwords.is_right_password("wrong password", first)


async def test_password_hashing_handles_unicode():
    hashed = await passwords.hash_password("গোল্ডেন-আওয়ার-২০২৭")
    assert await passwords.is_right_password("গোল্ডেন-আওয়ার-২০২৭", hashed)
    assert not await passwords.is_right_password("গোল্ডেন-আওয়ার-২০২৬", hashed)


# --- Clock ---


def test_clock_tracks_runs_independently_and_scales_time(monkeypatch):
    now_mono = 100.0
    monkeypatch.setattr(clock_mod.time, "monotonic", lambda: now_mono)

    clock = Clock()
    assert not clock.knows(1)
    clock.set(1, T0, seconds_per_minute=9)
    clock.set(2, T0 + timedelta(hours=1), seconds_per_minute=3)
    assert clock.knows(1) and clock.knows(2) and not clock.knows(3)

    now_mono = 118.0  # +18 real seconds -> +2 city min for run 1, +6 city min for run 2
    assert clock.now(1) == T0 + timedelta(minutes=2)
    assert clock.now(2) == T0 + timedelta(hours=1, minutes=6)

    assert clock.real_seconds(1, 5) == 45.0
    assert clock.real_seconds(1, -3) == 0.0
    assert clock.real_seconds_until(1, T0 + timedelta(minutes=12)) == pytest.approx(90.0)
    assert clock.real_seconds_until(1, T0) == 0.0


# --- Signals ---


async def test_signals_wakes_only_matching_run():
    signals = Signals()
    woke_1 = asyncio.Event()
    woke_2 = asyncio.Event()

    async def waiter(run_key: int, flag: asyncio.Event):
        await signals.wait(run_key, 2.0)
        flag.set()

    t1 = asyncio.create_task(waiter(1, woke_1))
    t2 = asyncio.create_task(waiter(2, woke_2))
    await asyncio.sleep(0.01)

    signals.fire(1)
    await asyncio.wait_for(woke_1.wait(), 0.5)
    assert not woke_2.is_set()
    t1.cancel()
    t2.cancel()
    await asyncio.gather(t1, t2, return_exceptions=True)


async def test_signals_wait_for_returns_immediately_or_after_fire_or_none_on_timeout():
    signals = Signals()
    state = {"value": None}

    async def look():
        return state["value"]

    assert await signals.wait_for(1, look, 0.02) is None

    async def update_soon():
        await asyncio.sleep(0.02)
        state["value"] = "READY"
        signals.fire(1)

    updater = asyncio.create_task(update_soon())
    assert await signals.wait_for(1, look, 1.0) == "READY"
    await updater

    # Immediate hit without waiting
    assert await signals.wait_for(1, look, 0.01) == "READY"


# --- Ledger ---


def test_account_unfrozen_subtracts_only_active_and_under_review_freezes():
    base = dict(id="NB-1", bank="NEON", type="SAVINGS", opened=date(2022, 1, 1), months=())
    unconnected = Account(**base, freezes=(), balance=None)
    assert unconnected.unfrozen is None

    connected = Account(
        **base,
        balance=100_000,
        freezes=(
            Freeze("F-1", 30_000, "NB-M03", "ACTIVE"),
            Freeze("F-2", 15_000, "NB-C14", "UNDER_REVIEW"),
            Freeze("F-3", 20_000, "NB-C14", "RELEASED"),
            Freeze("F-4", 10_000, "NB-C14", "EXPIRED"),
        ),
    )
    assert connected.unfrozen == 55_000


async def test_ledger_caches_transfers_and_reads_connected_and_unconnected_statements():
    fake_city = AsyncMock()
    fake_city.transfer.return_value = {
        "ref": "TX-1",
        "at": T0.isoformat(),
        "amount": 50_000,
        "memo": "rent",
        "from_account": "BC-1",
        "from_bank": "BCB",
        "to_account": "NB-1",
        "to_bank": "NEON",
    }
    ledger = Ledger(fake_city, "R-1")
    first = await ledger.transfer("TX-1")
    second = await ledger.transfer("TX-1")
    assert first == second
    assert fake_city.transfer.await_count == 1

    # Connected bank statement (newest first from API -> oldest first from Ledger)
    fake_city.transfers_of.return_value = [
        {
            "ref": "TX-3",
            "at": (T0 + timedelta(minutes=5)).isoformat(),
            "dir": "OUT",
            "amount": 5000,
            "memo": "atm",
            "other": CASH,
            "other_bank": CASH,
        },
        {
            "ref": "TX-2",
            "at": (T0 + timedelta(minutes=3)).isoformat(),
            "dir": "OUT",
            "amount": 1000,
            "memo": "again",
            "other": "NB-1",
            "other_bank": "NEON",
        },
        {
            "ref": "TX-1",
            "at": T0.isoformat(),
            "dir": "OUT",
            "amount": 50000,
            "memo": "first",
            "other": "NB-1",
            "other_bank": "NEON",
        },
    ]
    entries = await ledger.statement("BC-1")
    assert [(e.ref, e.first_time, e.other) for e in entries] == [
        ("TX-1", True, "NB-1"),
        ("TX-2", False, "NB-1"),
        ("TX-3", False, CASH),
    ]

    # Unconnected bank statement (uses dealt_before and resolves other account via transfer)
    fake_city.transfers_of.return_value = [
        {"ref": "TX-1", "at": T0.isoformat(), "dir": "IN", "amount": 50000, "other_bank": "BCB", "dealt_before": False},
    ]
    unconnected_entries = await ledger.statement("NB-1")
    assert len(unconnected_entries) == 1
    assert unconnected_entries[0].other == "BC-1"
    assert unconnected_entries[0].memo == "rent"
    assert unconnected_entries[0].first_time is True


async def test_ledger_reads_unconnected_account_with_own_freezes():
    fake_city = AsyncMock()
    fake_city.account.return_value = {
        "account_id": "OH-1",
        "bank": "OHB",
        "type": "PERSONAL",
        "opened": "2023-05-01",
        "monthly": [{"month": "2027-01", "in": 10000, "out": 2000, "count": 3}],
        "own_freezes": [{"freeze_id": "F-9", "amount": 5000, "basis": "OH-M05", "status": "ACTIVE"}],
    }
    account = await Ledger(fake_city, "R-1").account("OH-1")
    assert account.owner is None
    assert account.balance is None
    assert account.unfrozen is None
    assert len(account.freezes) == 1 and account.freezes[0].id == "F-9"


# --- City HTTP client retries ---


def test_city_error_retryability_matches_status_codes():
    for status in (429, 500, 503):
        assert CityError(status, "TEMP", "retry").can_retry is True
    for status in (400, 401, 403, 404, 409, 504):
        assert CityError(status, "STOP", "no retry").can_retry is False


async def test_city_retries_503_and_does_not_retry_504_or_409(monkeypatch):
    monkeypatch.setattr(city_mod.asyncio, "sleep", AsyncMock())
    responses = [
        httpx.Response(503, json={"error": "BANK_UNAVAILABLE", "message": "down"}),
        httpx.Response(200, json={"events": [{"n": 2}]}),
    ]
    transport = httpx.MockTransport(lambda req: responses.pop(0))
    client = City("http://city.test", "secret")
    await client.close()
    client._http = httpx.AsyncClient(base_url="http://city.test/v1", transport=transport)

    assert await client.events_after("R-1", 1) == [{"n": 2}]

    # 504 timeout must NOT auto-retry blindly (request may have taken effect)
    calls = 0

    def timeout_handler(req):
        nonlocal calls
        calls += 1
        return httpx.Response(504, text="gateway timeout")

    client._http = httpx.AsyncClient(base_url="http://city.test/v1", transport=httpx.MockTransport(timeout_handler))
    with pytest.raises(CityError) as err:
        await client.events_after("R-1", 2)
    assert calls == 1
    assert err.value.code == "NO_ERROR_CODE"
    await client.close()
