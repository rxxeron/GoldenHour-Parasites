"""Regression tests for Batch A fraud-decision and crash-recovery fixes."""

from datetime import UTC, date, datetime
from types import SimpleNamespace

from app.cases.casefile import CaseFile
from app.cases.suspicion import Verdict, assess
from app.db.pool import open_pool
from app.engine import store
from app.engine.ledger import Account, Entry
from app.rules.model import OrdinaryActivity

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
CITY = "http://city.test"


def test_brand_new_honest_account_does_not_auto_score_criminal():
    account = Account(
        id="DW-9001",
        bank="DOEL",
        type="PERSONAL",
        opened=date(2027, 1, 1),
        months=(),
        freezes=(),
        balance=5_000,
    )
    entry = Entry(
        ref="TX-1",
        at=NOW,
        incoming=True,
        amount=5_000,
        memo="",
        other="DW-1001",
        other_bank="DOEL",
        first_time=True,
    )
    usual = OrdinaryActivity(month_in=30_000, largest_payment=25_000)

    result = assess(account, [entry], "TX-1", usual, NOW)
    assert all(sign.name != "BUSIER_THAN_USUAL" for sign in result.signs)
    assert result.verdict is not Verdict.CRIMINAL

    big_entry = Entry(
        ref="TX-2",
        at=NOW,
        incoming=True,
        amount=70_000,
        memo="",
        other="DW-1002",
        other_bank="DOEL",
        first_time=True,
    )
    big_result = assess(account, [big_entry], "TX-2", usual, NOW)
    assert any(sign.name == "BUSIER_THAN_USUAL" for sign in big_result.signs)


async def test_reused_run_id_after_ended_opens_new_run_and_waiting_skips_ended(db):
    old, _ = await store.save_event(
        db,
        CITY,
        {"run_id": "R-REUSE", "n": 1, "kind": "BANK_JOINED", "at": NOW.isoformat(), "bank": "BCB", "token": "t1"},
    )
    await store.end_run(db, old.run_key)
    assert await store.waiting_events(db) == []

    new, is_new = await store.save_event(
        db,
        CITY,
        {
            "run_id": "R-REUSE",
            "n": 2,
            "kind": "RUN_STARTED",
            "at": NOW.isoformat(),
            "starts_at": NOW.isoformat(),
            "ends_at": NOW.isoformat(),
            "seconds_per_minute": 9,
        },
    )
    assert is_new
    assert new.run_key != old.run_key


async def test_next_name_reuses_in_flight_action_after_restart(db):
    run, _ = await store.save_event(
        db,
        CITY,
        {"run_id": "R-ACT", "n": 1, "kind": "BANK_JOINED", "at": NOW.isoformat(), "bank": "BCB", "token": "t2"},
    )
    case_key = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, opened_at)
           values ($1, 'K-1', 'BCB', 'C-1', 'THEFT', $2) returning case_key""",
        run.run_key,
        NOW,
    )
    await db.execute(
        "insert into actions (case_key, name, request) values ($1, 'renew F-1 #1', $2)",
        case_key,
        {"type": "REQUEST_FREEZE"},
    )
    case = CaseFile(
        SimpleNamespace(db=db, city=None), store.RunningRun(run.run_key, run.run_id, NOW, 9), case_key, "K-1"
    )
    assert await case.next_name("renew F-1") == "renew F-1 #1"

    await db.execute(
        "update actions set result = $2 where case_key = $1 and name = 'renew F-1 #1'",
        case_key,
        {"status": "ACCEPTED"},
    )
    assert await case.next_name("renew F-1") == "renew F-1 #2"


async def test_an_older_database_gets_the_time_of_rule_changes(db, database_url):
    """Without it, a restart can't confirm the freezes that a rule change put under review."""
    await db.execute("alter table rule_changes drop column changed_at")
    again = await open_pool(database_url)
    try:
        assert await again.fetch("select changed_at from rule_changes") == []
    finally:
        await again.close()
