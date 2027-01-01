"""The reasoning that needs no city: which transfers were stolen, where the money is, and who holds it."""

from datetime import date, datetime, timedelta

from app.cases.search import pick_stolen
from app.cases.suspicion import Verdict, assess
from app.cases.tracing import follow
from app.cases.understand import named_transfers
from app.engine.ledger import CASH, Account, Entry, Month, Transfer
from app.llm.facts import Payment
from app.llm.messages import MessageFacts
from app.rules.library import FREEZE_RULES, ORDINARY_ACTIVITY
from app.rules.model import Evidence

NOW = datetime.fromisoformat("2027-01-01T23:10:00+06:00")


def minutes_ago(minutes: int) -> datetime:
    return NOW - timedelta(minutes=minutes)


def entry(ref: str, ago: int, amount: int, other: str, *, incoming: bool, first_time: bool = True) -> Entry:
    bank = CASH if other == CASH else "NEON"
    return Entry(ref, minutes_ago(ago), incoming, amount, "", other, bank, first_time and other != CASH)


def account(kind: str, months_in: list[int]) -> Account:
    """`months_in` is newest first and starts with January 2027."""
    names = ["2027-01", "2026-12", "2026-11", "2026-10", "2026-09", "2026-08"]
    months = tuple(Month(name, money, money, 5) for name, money in zip(names, months_in, strict=False))
    return Account("NB-1", "NEON", kind, date(2022, 1, 1), months, ())


async def trail_of(theft: Transfer, statements: dict[str, list[Entry]], **options):
    async def statement_of(account_id: str) -> list[Entry]:
        return statements.get(account_id, [])

    return await follow([theft], statement_of, **options)


THEFT = Transfer("TX-1", minutes_ago(9), 85_000, "", "BC-1", "BCB", "BC-2", "BCB")
SPLIT = {
    "BC-2": [
        entry("TX-2", 6, 50_000, "NB-1", incoming=False),
        entry("TX-3", 5, 35_000, "DW-1", incoming=False),
        entry("TX-4", 4, 800, "SK-1", incoming=False, first_time=False),
    ]
}


async def test_stolen_money_is_followed_when_it_splits():
    trail = await trail_of(THEFT, SPLIT)
    assert {name: holding.amount for name, holding in trail.holdings.items()} == {
        "BC-2": 0,
        "NB-1": 50_000,
        "DW-1": 35_000,
    }
    assert trail.holdings["NB-1"].refs == ["TX-2"]


async def test_cash_that_was_taken_out_is_gone():
    trail = await trail_of(THEFT, {"BC-2": [entry("TX-2", 3, 60_000, CASH, incoming=False)]})
    assert trail.cashed_out == 60_000
    assert trail.holdings["BC-2"].amount == 25_000


async def test_money_under_a_freeze_does_not_leave():
    spent_later = {"BC-2": [entry("TX-2", 3, 5_000, CASH, incoming=False)]}
    trail = await trail_of(THEFT, spent_later, held=lambda account_id, at: 85_000)
    assert trail.holdings["BC-2"].amount == 85_000
    assert trail.cashed_out == 0


def test_other_payments_of_the_same_attack_are_found():
    statement = [
        entry("TX-0", 600, 4_000, "BC-9", incoming=False),
        entry("TX-1", 9, 20_000, "NB-1", incoming=False),
        entry("TX-2", 8, 22_000, "DW-1", incoming=False),
        entry("TX-3", 7, 300, "SK-1", incoming=False, first_time=False),
    ]
    assert [stolen.ref for stolen in pick_stolen(statement, {"TX-1"}, 42_000)] == ["TX-1", "TX-2"]


def test_the_amount_finds_a_theft_that_has_no_transfer_number():
    statement = [
        entry("TX-1", 90, 2_000, "NB-1", incoming=False),
        entry("TX-2", 8, 35_000, "SK-1", incoming=False),
    ]
    assert [stolen.ref for stolen in pick_stolen(statement, set(), 35_000)] == ["TX-2"]
    assert pick_stolen(statement, set(), 90_000) == []


def test_a_sleeping_account_that_suddenly_gets_money_looks_criminal():
    payment = entry("TX-1", 5, 20_000, "BC-1", incoming=True)
    mule = account("STUDENT", [20_000])
    months = (*mule.months, Month("2026-08", 5_000, 4_000, 2))
    mule = Account("NB-1", "NEON", "STUDENT", mule.opened, months, ())
    found = assess(mule, [payment], "TX-1", ORDINARY_ACTIVITY["NEON"]["STUDENT"], NOW)
    assert found.verdict is Verdict.CRIMINAL


def test_a_shop_that_the_caller_paid_before_looks_honest():
    earlier = entry("TX-0", 60 * 24 * 30, 18_000, "BC-1", incoming=True)
    payment = entry("TX-1", 90, 18_500, "BC-1", incoming=True, first_time=False)
    shop = account("BUSINESS", [18_500, 52_000, 47_000, 49_000, 48_000, 47_000])
    found = assess(shop, [earlier, payment], "TX-1", None, NOW)
    assert found.verdict is Verdict.HONEST


def test_each_bank_gets_the_evidence_it_asks_for():
    rules = {rule.document: rule for rule in FREEZE_RULES}
    assert Evidence.APPROVAL in rules["BC-M04"].evidence_for(130_000)
    assert Evidence.APPROVAL not in rules["BC-M04"].evidence_for(100_000)
    assert Evidence.POLICE_REPORT in rules["NB-M03"].evidence_for(50_000)
    assert Evidence.POLICE_REPORT not in rules["NB-C14"].evidence_for(50_000)
    assert Evidence.POLICE_REPORT in rules["NB-C14"].evidence_to_confirm(50_000)
    assert rules["OH-M05"].channel_at(NOW) is None
    assert rules["OH-M05"].channel_at(NOW + timedelta(minutes=20)) == "NIGHT"


def test_a_transfer_number_is_found_however_it_is_written():
    facts = MessageFacts.model_construct(payments=[Payment.model_construct(transfer_id="TX-7043816")])
    assert named_transfers("tx ৭০৪৩৮১৬ dekhen", None, facts) == {"TX-7043816"}
    assert named_transfers("TX-1 ar TX-2", "TX-3", facts) == {"TX-1", "TX-2", "TX-3", "TX-7043816"}
