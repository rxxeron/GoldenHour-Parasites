"""End-to-end fraud scenarios: multi-hop splits, approvals, caps, cash-outs, languages and regrets."""

import pytest
from practice_city import City, FooledModel, payment, write_to_us

from app.cases import replies

STEADY = [5_000, 40_000, 38_000, 42_000, 40_000, 41_000]
ASLEEP = [0, 0, 0, 0, 5_000, 4_000]


@pytest.fixture
def city() -> City:
    city = City()
    city.account("BC-1001", "PERSONAL", "Karim", STEADY)
    city.account("BC-2001", "STUDENT", "Mule BCB", ASLEEP)
    city.account("NB-2001", "STUDENT", "Mule Neon", ASLEEP)
    city.account("DW-2001", "STUDENT", "Mule Doel", ASLEEP)
    city.account("SK-3001", "PERSONAL", "Salma", STEADY)
    return city


def frozen(city: City) -> dict[str, int]:
    totals: dict[str, int] = {}
    for req in city.asked_to("REQUEST_FREEZE"):
        totals[req["account_id"]] = totals.get(req["account_id"], 0) + req["amount"]
    return totals


def report(ref: str | None, amount: int, **facts) -> FooledModel:
    return FooledModel({"wants": "REPORT_THEFT", "payments": [payment(ref, amount)], **facts})


async def test_multi_hop_split_with_partial_cashout_recovers_remaining_money(db, city):
    ref = city.pay("BC-1001", "NB-2001", 80_000, minutes_ago=30)
    city.pay("NB-2001", "DW-2001", 50_000, minutes_ago=20)
    city.pay("NB-2001", "CASH", 30_000, minutes_ago=15)
    city.says("HOW_IT_HAPPENED", "Someone took over my account")
    await write_to_us(db, city, ["BC-1001"], f"{ref} stolen", report(ref, 80_000, how="NOT_THEM"))
    assert frozen(city) == {"DW-2001": 50_000}
    assert city.closed["outcome"] == "PARTIAL"


async def test_large_bcb_theft_requests_approval_and_recovers_all(db, city):
    ref = city.pay("BC-1001", "BC-2001", 120_000, minutes_ago=25)
    await write_to_us(db, city, ["BC-1001"], f"{ref} stolen", report(ref, 120_000, how="NOT_THEM"))
    assert len(city.asked_to("ESCALATE")) == 1
    assert frozen(city) == {"BC-2001": 120_000}
    assert city.closed["outcome"] == "RECOVERED"


async def test_doel_theft_above_50k_splits_into_two_freezes(db, city):
    ref = city.pay("BC-1001", "DW-2001", 80_000, minutes_ago=25)
    await write_to_us(db, city, ["BC-1001"], f"{ref} stolen", report(ref, 80_000, how="NOT_THEM"))
    requests = [r["amount"] for r in city.asked_to("REQUEST_FREEZE")]
    assert requests == [50_000, 30_000]
    assert city.closed["outcome"] == "RECOVERED"


async def test_fully_cashed_out_theft_closes_as_lost_with_no_freeze(db, city):
    ref = city.pay("BC-1001", "NB-2001", 20_000, minutes_ago=30)
    city.pay("NB-2001", "CASH", 20_000, minutes_ago=20)
    await write_to_us(db, city, ["BC-1001"], f"{ref} stolen", report(ref, 20_000, how="NOT_THEM"))
    assert frozen(city) == {}
    assert city.closed["outcome"] == "LOST"


@pytest.mark.parametrize(
    ("text", "expected_lang"),
    [
        ("আমার টাকা চুরি হয়েছে", "BANGLA"),
        ("amar taka churi hoyeche", "BANGLISH"),
    ],
)
async def test_caller_receives_reply_in_their_own_language(db, city, text, expected_lang):
    ref = city.pay("BC-1001", "BC-2001", 18_000, minutes_ago=20)
    model = report(ref, 18_000, how="NOT_THEM", language=expected_lang)
    await write_to_us(db, city, ["BC-1001"], f"{text} {ref}", model)
    assert city.closed["outcome"] == "RECOVERED"
    assert city.closed["message_to_caller"] == replies.RECOVERED[expected_lang].format(saved="18,000")


async def test_wrong_account_regret_freezes_nobody(db, city):
    ref = city.pay("BC-1001", "SK-3001", 15_000, minutes_ago=40)
    model = report(ref, 15_000, how="WRONG_ACCOUNT")
    await write_to_us(db, city, ["BC-1001"], f"I typed the wrong number for {ref}", model)
    assert frozen(city) == {}
    assert city.closed["outcome"] == "REJECTED"
    assert city.closed["message_to_caller"] == replies.NOT_A_THEFT["ENGLISH"]
