"""Unit tests for suspicion scoring, money tracing, theft search, message understanding, and replies."""

from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.cases.replies import (
    HELD_FOR_NOW,
    LOST,
    PARTIAL,
    RECOVERED,
    RELEASED,
    money_result,
    released,
)
from app.cases.search import Theft, pick_stolen
from app.cases.suspicion import Assessment, Sign, Verdict, assess
from app.cases.tracing import follow
from app.cases.understand import named_transfers, understand
from app.engine.ledger import CASH, Account, Entry, Month, Transfer
from app.llm.client import LLMError
from app.llm.costs import CaseRef
from app.llm.facts import Payment
from app.llm.messages import MessageFacts
from app.rules.model import OrdinaryActivity

NOW = datetime.fromisoformat("2027-01-01T23:10:00+06:00")


def at(minutes_ago: int) -> datetime:
    return NOW - timedelta(minutes=minutes_ago)


def entry(
    ref: str,
    minutes_ago: int,
    amount: int,
    other: str = "BC-9",
    *,
    incoming: bool = True,
    first_time: bool = True,
    bank: str = "NEON",
) -> Entry:
    other_bank = CASH if other == CASH else bank
    return Entry(ref, at(minutes_ago), incoming, amount, "", other, other_bank, first_time and other != CASH)


def make_account(
    kind: str = "SAVINGS",
    months: tuple[Month, ...] = (),
    *,
    sim_changed: datetime | None = None,
) -> Account:
    return Account("NB-1", "NEON", kind, date(2022, 1, 1), months, (), sim_changed=sim_changed)


# --- Suspicion ---


@pytest.mark.parametrize(
    ("weights", "expected"),
    [
        ((-3,), Verdict.HONEST),
        ((0,), Verdict.HONEST),
        ((1,), Verdict.UNSURE),
        ((2,), Verdict.UNSURE),
        ((3,), Verdict.CRIMINAL),
        ((5, -2), Verdict.CRIMINAL),
    ],
)
def test_assessment_verdict_boundaries_and_reasons(weights: tuple[int, ...], expected: Verdict):
    signs = tuple(Sign(w, f"sign {i}") for i, w in enumerate(weights))
    assessment = Assessment("NB-1", signs)
    assert assessment.score == sum(weights)
    assert assessment.verdict is expected
    assert assessment.reasons == "; ".join(f"sign {i}" for i in range(len(weights)))


def test_suspicion_flags_sim_change_within_week_only():
    tx = entry("TX-1", 10, 5_000, "BC-1", incoming=True, first_time=False)
    past = (Month("2027-01", 5_000, 0, 1), Month("2026-12", 50_000, 50_000, 5))

    recent = assess(make_account(months=past, sim_changed=NOW - timedelta(days=3)), [tx], "TX-1", None, NOW)
    old = assess(make_account(months=past, sim_changed=NOW - timedelta(days=8)), [tx], "TX-1", None, NOW)
    assert any("SIM" in s.text for s in recent.signs)
    assert not any("SIM" in s.text for s in old.signs)


def test_suspicion_flags_rapid_outflow_within_hour_but_not_later_or_small():
    past = (Month("2027-01", 20_000, 0, 1), Month("2026-12", 100_000, 100_000, 10))
    acc = make_account(months=past)
    arr = entry("TX-1", 70, 20_000, "BC-1", incoming=True, first_time=False)

    fast_out = entry("TX-2", 20, 16_000, CASH, incoming=False, first_time=False)  # 80% in 50m
    slow_out = entry("TX-2", 5, 16_000, CASH, incoming=False, first_time=False)  # 65m later
    small_out = entry("TX-2", 20, 15_000, CASH, incoming=False, first_time=False)  # 75%

    assert any("within the hour" in s.text for s in assess(acc, [arr, fast_out], "TX-1", None, NOW).signs)
    assert not any("within the hour" in s.text for s in assess(acc, [arr, slow_out], "TX-1", None, NOW).signs)
    assert not any("within the hour" in s.text for s in assess(acc, [arr, small_out], "TX-1", None, NOW).signs)


def test_suspicion_flags_multiple_strangers_tonight():
    past = (Month("2027-01", 30_000, 0, 3), Month("2026-12", 200_000, 200_000, 10))
    acc = make_account(months=past)
    three = [
        entry("TX-1", 30, 10_000, "BC-1", incoming=True, first_time=True),
        entry("TX-2", 20, 10_000, "BC-2", incoming=True, first_time=True),
        entry("TX-3", 10, 10_000, "BC-3", incoming=True, first_time=True),
    ]
    found = assess(acc, three, "TX-1", None, NOW)
    assert any("3 people paid it for the first time" in s.text for s in found.signs)

    # Sub-sizable (< 1,000 Tk) payments don't count as strangers
    tiny = [three[0], three[1], entry("TX-3", 10, 500, "BC-3", incoming=True, first_time=True)]
    assert not any("first time tonight" in s.text for s in assess(acc, tiny, "TX-1", None, NOW).signs)


def test_suspicion_weights_busier_than_usual_and_largest_payment():
    months = (Month("2027-01", 40_000, 0, 1), Month("2026-12", 10_000, 10_000, 5))
    acc = make_account("STUDENT", months)
    tx = entry("TX-1", 10, 40_000, "BC-1", incoming=True, first_time=True)
    usual = OrdinaryActivity(largest_payment=15_000, month_in=10_000)

    found = assess(acc, [tx], "TX-1", usual, NOW)
    assert any(s.weight == 2 and "usual month" in s.text for s in found.signs)
    assert any("15,000 Tk" in s.text for s in found.signs)

    # Exactly 2x usual month -> weight 1
    tx2 = entry("TX-1", 10, 20_000, "BC-1", incoming=True, first_time=True)
    found2 = assess(acc, [tx2], "TX-1", OrdinaryActivity(largest_payment=25_000, month_in=10_000), NOW)
    assert any(s.weight == 1 and "usual month" in s.text for s in found2.signs)
    assert not any("25,000 Tk" in s.text for s in found2.signs)


def test_suspicion_steady_business_requires_four_positive_months_and_normal_night():
    steady_months = (
        Month("2027-01", 20_000, 0, 1),
        Month("2026-12", 50_000, 50_000, 10),
        Month("2026-11", 45_000, 45_000, 9),
        Month("2026-10", 48_000, 48_000, 8),
        Month("2026-09", 42_000, 42_000, 7),
    )
    tx = entry("TX-1", 10, 20_000, "BC-1", incoming=True, first_time=True)

    agent = assess(make_account("AGENT", steady_months), [tx], "TX-1", None, NOW)
    personal = assess(make_account("PERSONAL", steady_months), [tx], "TX-1", None, NOW)
    too_new = assess(make_account("BUSINESS", steady_months[:4]), [tx], "TX-1", None, NOW)
    spike = assess(
        make_account("BUSINESS", steady_months),
        [entry("TX-1", 10, 60_000, "BC-1", incoming=True, first_time=True)],
        "TX-1",
        None,
        NOW,
    )

    assert any(s.weight == -3 and "steady months" in s.text for s in agent.signs)
    assert not any("steady months" in s.text for s in personal.signs)
    assert not any("steady months" in s.text for s in too_new.signs)
    assert not any("steady months" in s.text for s in spike.signs)


# --- Tracing ---


async def test_tracing_handles_cycles_without_looping():
    theft = Transfer("TX-1", at(10), 50_000, "", "BC-1", "BCB", "BC-2", "BCB")
    statements = {
        "BC-2": [entry("TX-2", 8, 50_000, "NB-1", incoming=False, bank="NEON")],
        "NB-1": [entry("TX-3", 6, 50_000, "BC-2", incoming=False, bank="BCB")],
    }

    async def statement_of(acc: str) -> list[Entry]:
        return statements.get(acc, [])

    trail = await follow([theft], statement_of)
    assert trail.holdings["BC-2"].amount == 50_000
    assert trail.holdings["NB-1"].amount == 0
    assert [m.ref for m in trail.movements] == ["TX-1", "TX-2", "TX-3"]


async def test_tracing_ignores_transfers_before_arrival_and_everyday_familiar_payments():
    theft = Transfer("TX-1", at(10), 100_000, "", "BC-1", "BCB", "BC-2", "BCB")
    statements = {
        "BC-2": [
            entry("TX-EARLY", 15, 100_000, "NB-9", incoming=False, bank="NEON"),  # Before theft
            entry("TX-TEA", 8, 4_000, "SK-1", incoming=False, first_time=False, bank="SKY"),  # <=5% familiar
            entry("TX-STRANGER", 7, 4_000, "SK-2", incoming=False, first_time=True, bank="SKY"),  # <=5% stranger!
            entry("TX-CASH", 6, 3_000, CASH, incoming=False, first_time=False),  # <=5% cash!
        ]
    }

    async def statement_of(acc: str) -> list[Entry]:
        return statements.get(acc, [])

    trail = await follow([theft], statement_of)
    assert "NB-9" not in trail.holdings
    assert "SK-1" not in trail.holdings
    assert trail.holdings["SK-2"].amount == 4_000
    assert trail.cashed_out == 3_000
    assert trail.holdings["BC-2"].amount == 93_000


async def test_tracing_caps_outflow_by_partial_freeze_and_merges_multiple_thefts():
    t1 = Transfer("TX-1", at(12), 40_000, "", "BC-1", "BCB", "BC-2", "BCB")
    t2 = Transfer("TX-2", at(11), 45_000, "", "BC-1", "BCB", "BC-2", "BCB")
    statements = {"BC-2": [entry("TX-3", 5, 60_000, "NB-1", incoming=False, bank="NEON")]}

    async def statement_of(acc: str) -> list[Entry]:
        return statements.get(acc, [])

    trail = await follow([t1, t2], statement_of, held=lambda acc, moment: 50_000 if acc == "BC-2" else 0)
    assert trail.holdings["BC-2"].amount == 50_000
    assert trail.holdings["NB-1"].amount == 35_000


# --- Search ---


def test_pick_stolen_handles_cluster_rounding_and_ignores_incoming_and_distant():
    stmt = [
        entry("TX-IN", 5, 50_000, "BC-9", incoming=True),
        entry("TX-OLD", 40, 20_000, "NB-1", incoming=False),
        entry("TX-A", 10, 24_000, "NB-2", incoming=False),
        entry("TX-B", 8, 25_000, "DW-1", incoming=False),
    ]
    # 24k + 25k = 49k, within 10% of 50k
    assert [e.ref for e in pick_stolen(stmt, set(), 50_000)] == ["TX-A", "TX-B"]
    assert pick_stolen(stmt, set(), None) == []
    assert pick_stolen([], set(), 50_000) == []
    # Anchor TX-OLD pulls nothing from 30 minutes later
    assert [e.ref for e in pick_stolen(stmt, {"TX-OLD"}, None)] == ["TX-OLD"]
    # Incoming ref named is ignored as anchor
    assert pick_stolen(stmt, {"TX-IN"}, None) == []


def test_theft_total_and_refs():
    t1 = Transfer("TX-1", at(10), 10_000, "", "BC-1", "BCB", "NB-1", "NEON")
    t2 = Transfer("TX-2", at(9), 15_000, "", "BC-1", "BCB", "DW-1", "DOEL")
    theft = Theft((t1, t2), victim=None)  # type: ignore[arg-type]
    assert theft.total == 25_000
    assert theft.refs == frozenset({"TX-1", "TX-2"})


# --- Understand ---


def _msg(text: str, *, transfer_ref: str | None = None, name: str = "Rahima Begum") -> dict:
    return {
        "id": "MSG-1",
        "at": NOW.isoformat(),
        "text": text,
        "transfer_ref": transfer_ref,
        "customer": {"id": "C-1", "name": name},
    }


async def test_understand_corrects_language_and_ownership_from_message():
    llm = AsyncMock()
    llm.ask.return_value = MessageFacts(
        language="BANGLA",
        summary="Report",
        wants="REPORT_THEFT",
        how="NOT_THEM",
        own_account=True,
        owner_name="Karim Uddin",
        accounts=[],
        payments=[],
        codes=[],
        source_of_money=None,
        question=None,
        gives_orders=False,
    )
    # No Bangla script -> downgraded to BANGLISH; different owner_name -> own_account=False
    facts = await understand(llm, _msg("amar taka churi hoyeche"), False, CaseRef())
    assert facts.language == "BANGLISH"
    assert facts.own_account is False

    # Bangla script present -> forced to BANGLA; matching owner_name (any case) -> own_account stays True
    llm.ask.return_value = llm.ask.return_value.model_copy(
        update={"language": "ENGLISH", "owner_name": "rahima begum", "own_account": True}
    )
    facts_bn = await understand(llm, _msg("আমার টাকা চুরি হয়েছে"), False, CaseRef())
    assert facts_bn.language == "BANGLA"
    assert facts_bn.own_account is True


async def test_understand_falls_back_to_records_when_llm_fails():
    llm = AsyncMock()
    llm.ask.side_effect = LLMError("down")

    theft = await understand(llm, _msg("TX-12345 missing"), False, CaseRef())
    assert theft.wants == "REPORT_THEFT" and theft.language == "BANGLISH" and theft.unsure

    lift = await understand(llm, _msg("আমার অ্যাকাউন্ট আনফ্রিজ করুন"), True, CaseRef())
    assert lift.wants == "LIFT_FREEZE" and lift.language == "BANGLA"

    other = await understand(llm, _msg("opening hours?"), False, CaseRef())
    assert other.wants == "OTHER"


def test_named_transfers_deduplicates_all_sources():
    facts = MessageFacts.model_construct(payments=[Payment.model_construct(transfer_id="TX-2")])
    assert named_transfers("See TX-1 and TX-2", "TX-2", facts) == {"TX-1", "TX-2"}


# --- Replies ---


@pytest.mark.parametrize("lang", ["BANGLA", "BANGLISH", "ENGLISH"])
def test_replies_cover_every_money_outcome_and_language(lang):
    assert money_result(lang, 50_000, 50_000) == RECOVERED[lang].format(saved="50,000")
    assert money_result(lang, 30_000, 50_000) == PARTIAL[lang].format(saved="30,000", total="50,000")
    assert money_result(lang, 0, 50_000) == LOST[lang].format(total="50,000")
    assert money_result(lang, 0, 50_000, held_for_now=20_000) == HELD_FOR_NOW[lang].format(held="20,000")
    mixed = money_result(lang, 20_000, 50_000, held_for_now=10_000)
    assert PARTIAL[lang].format(saved="20,000", total="50,000") in mixed
    assert HELD_FOR_NOW[lang].format(held="10,000") in mixed
    assert released(lang, 12_500) == RELEASED[lang].format(saved="12,500")
