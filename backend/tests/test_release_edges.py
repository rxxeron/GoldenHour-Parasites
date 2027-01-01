"""Integration tests for ReleaseCase edge cases and mid-run rule change confirmation."""

from datetime import datetime, timedelta
from types import SimpleNamespace

from practice_city import City, CityApi, Clock, FooledModel, Signals, write_to_us

from app.cases import replies
from app.cases.rule_change import confirm_again
from app.engine.store import RunningRun
from app.llm.client import SCHEMA as LLM_TABLES
from app.rules.finder import open_rule_book

START = datetime.fromisoformat("2027-01-01T22:00:00+06:00")
STEADY = [5_000, 40_000, 38_000, 42_000, 40_000, 41_000]


async def test_release_refused_when_caller_gives_no_source_of_money(db):
    city = City()
    city.account("DW-4001", "BUSINESS", "Karim Traders", STEADY)
    city.account("NB-2002", "SALARY", "Nila", [1_000, 45_000, 45_000, 45_000, 45_000, 45_000])
    for month in range(5):
        city.pay("DW-4001", "NB-2002", 45_000, minutes_ago=40 + month * 30 * 24 * 60, memo="salary")
    city.accounts["NB-2002"]["freezes"] = [
        {"freeze_id": "FZ-9", "amount": 45_000, "basis": "NB-M03", "status": "ACTIVE"}
    ]
    # Caller never answers SOURCE_OF_MONEY
    await write_to_us(db, city, ["NB-2002"], "Unfreeze my account", FooledModel({"wants": "LIFT_FREEZE"}))
    assert city.asked_to("RELEASE_FREEZE") == []
    assert city.closed["outcome"] == "RELEASE_REFUSED"
    assert city.closed["message_to_caller"] == replies.RELEASE_REFUSED["ENGLISH"]


async def test_confirm_again_ignores_unknown_freeze_and_notes_doubt_for_non_freeze_doc(db):
    await db.execute(LLM_TABLES)
    run_key = await db.fetchval(
        """insert into runs (city_url, run_id, status, ends_at, seconds_per_minute)
           values ('city', 'R-1', 'RUNNING', $1, 9) returning run_key""",
        START + timedelta(hours=2),
    )
    case_key = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, opened_at)
           values ($1, 'K-1', 'BCB', 'C-1', 'THEFT', $2) returning case_key""",
        run_key,
        START,
    )
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis,
                                since, renewed_at)
           values ($1, 'FZ-1', $2, 'BCB', 'BC-2001', 20000, 'PERMANENT', 'UNDER_REVIEW', 'BC-M04', $3, $3)""",
        run_key,
        case_key,
        START,
    )

    city = City()
    api = CityApi(city)
    model = FooledModel({})
    rules = await open_rule_book(db, model, api)
    tools = SimpleNamespace(db=db, city=api, llm=model, clock=Clock(city), signals=Signals(), rules=rules)
    run = RunningRun(run_key=run_key, run_id="R-1", ends_at=START + timedelta(hours=2), seconds_per_minute=9)

    # Unknown freeze id is silently ignored
    await confirm_again(tools, run, "FZ-UNKNOWN", "BC-M04")
    assert await db.fetchval("select count(*) from steps") == 0

    # Document with no matching freeze rule records a doubt and sends no CONFIRM_FREEZE
    await confirm_again(tools, run, "FZ-1", "BC-NOT-A-RULE")
    assert city.asked_to("CONFIRM_FREEZE") == []
    doubt = await db.fetchval("select unsure from steps where kind = 'CONFIRM'")
    assert "names no way to freeze money" in doubt
