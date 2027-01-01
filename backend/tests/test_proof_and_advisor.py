"""Unit tests for Proof gathering, Advisor, second_opinion, Token cost math, and ReleaseCase helpers."""

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.cases import proof as proof_mod
from app.cases.casefile import Answer
from app.cases.proof import Proof, _result
from app.cases.release import ReleaseCase, _bank_reason
from app.cases.search import Theft
from app.cases.second_opinion import second_opinion
from app.cases.suspicion import Assessment, Sign
from app.engine.ledger import Account, Entry, Month, Transfer
from app.llm import advisor as advisor_mod
from app.llm.advisor import MODEL, Advisor
from app.llm.client import LLMError
from app.llm.costs import PRICES, CaseRef, Tokens

NOW = datetime.fromisoformat("2027-01-01T23:10:00+06:00")


# --- Tokens & Cost Math ---


def test_tokens_from_usage_counts_thought_tokens_as_output_and_prices_all_models():
    usage = {
        "total_input_tokens": 1_000_000,
        "total_cached_tokens": 200_000,
        "total_output_tokens": 600_000,
        "total_thought_tokens": 400_000,
    }
    tokens = Tokens.from_usage(usage)
    assert tokens == Tokens(input=1_000_000, cached=200_000, output=1_000_000)
    # gemini-4-neon: 800k * 3.00 + 200k * 0.15 + 1M * 15.00 = 2.40 + 0.03 + 15.00 = 17.43
    assert tokens.cost("gemini-4-neon") == Decimal("17.43")
    assert tokens.cost("gemma-4-26b-a4b-it") == Decimal("0")
    for model in PRICES:
        assert tokens.cost(model) >= 0


def test_tokens_from_empty_usage_defaults_to_zero():
    assert Tokens.from_usage({}) == Tokens(0, 0, 0)
    assert Tokens.from_usage({"total_input_tokens": None}).cost("gemini-helium") == Decimal("0")


# --- Proof ---


def _theft(amount: int) -> Theft:
    tx = Transfer("TX-1", NOW, amount, "", "BC-1", "BCB", "NB-1", "NEON")
    victim = SimpleNamespace(message_id="MSG-1")
    return Theft((tx,), victim)  # type: ignore[arg-type]


async def test_proof_statement_falls_back_through_questions_and_caches_answer():
    asked: list[str] = []

    async def ask(info: str, msg_id: str) -> Answer | None:
        asked.append(info)
        if info == "AMOUNT_AND_TIME":
            return Answer("ST-2", "50,000 Tk at 10pm", ())
        return None

    case = SimpleNamespace(
        run=SimpleNamespace(run_key=1),
        minutes_left=30,
        ask=ask,
        tools=SimpleNamespace(clock=SimpleNamespace(real_seconds=lambda rk, m: 0.05)),
    )
    proof = Proof(case, _theft(10_000))  # type: ignore[arg-type]
    assert await proof.statement() == "ST-2"
    assert asked == ["HOW_IT_HAPPENED", "AMOUNT_AND_TIME"]
    assert proof.statement_in_hand == "ST-2"
    # Second call reuses the already-resolved tasks
    assert await proof.statement() == "ST-2"
    assert asked == ["HOW_IT_HAPPENED", "AMOUNT_AND_TIME"]


async def test_proof_ask_at_once_requests_police_report_only_above_threshold(monkeypatch):
    asked: list[str] = []

    async def ask(info: str, msg_id: str) -> Answer | None:
        asked.append(info)
        return Answer("ST-1", "details", ({"id": "F-1", "url": "/f/1"},))

    monkeypatch.setattr(proof_mod, "check_police_report", AsyncMock(return_value="F-1"))
    case = SimpleNamespace(
        run=SimpleNamespace(run_key=1),
        minutes_left=30,
        ask=ask,
        tools=SimpleNamespace(clock=SimpleNamespace(real_seconds=lambda rk, m: 0.05)),
    )

    small = Proof(case, _theft(10_000))  # type: ignore[arg-type]
    small.ask_at_once()
    await asyncio.sleep(0.02)
    assert "POLICE_REPORT" not in asked
    small.stop()

    asked.clear()
    big = Proof(case, _theft(50_000))  # type: ignore[arg-type]
    big.ask_at_once()
    await asyncio.sleep(0.02)
    assert "POLICE_REPORT" in asked
    assert big.report_in_hand == "F-1"
    big.stop()


async def test_proof_police_report_within_returns_none_on_timeout():
    never = asyncio.Event()

    async def slow_ask(info: str, msg_id: str):
        await never.wait()

    case = SimpleNamespace(
        run=SimpleNamespace(run_key=1),
        minutes_left=10,
        ask=slow_ask,
        tools=SimpleNamespace(clock=SimpleNamespace(real_seconds=lambda rk, m: 0.02)),
    )
    proof = Proof(case, _theft(50_000))  # type: ignore[arg-type]
    assert await proof.police_report_within(5) is None
    proof.stop()


async def test_result_helper_handles_cancelled_and_failed_tasks():
    async def boom():
        raise RuntimeError("fail")

    failed = asyncio.create_task(boom())
    with pytest.raises(RuntimeError):
        await failed
    assert _result(failed) is None

    cancelled = asyncio.create_task(asyncio.sleep(10))
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert _result(cancelled) is None


# --- Advisor ---


async def test_advisor_returns_likelihood_and_saves_call(monkeypatch):
    saved: list[dict] = []

    async def fake_save(db, case, **kwargs):
        saved.append(kwargs)

    monkeypatch.setattr(advisor_mod, "save_call", fake_save)
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={"answers": {"theft": {"noul": 0.92}}, "usage": {"total_tokens": 500}},
        )
    )
    adv = Advisor(db=None, api_key="k")  # type: ignore[arg-type]
    await adv.close()
    adv._http = httpx.AsyncClient(transport=transport)

    score = await adv.likelihood_of_theft("material", CaseRef(run_key=1, case_key=2))
    assert score == pytest.approx(0.92)
    assert len(saved) == 1
    assert saved[0]["model"] == MODEL
    assert saved[0]["tokens"] == Tokens(input=500)
    await adv.close()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="down"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"answers": {}}),
        httpx.Response(200, json={"answers": {"theft": {"noul": "not-a-float"}}}),
    ],
)
async def test_advisor_returns_none_on_http_or_shape_error(response):
    adv = Advisor(db=None, api_key="k")  # type: ignore[arg-type]
    await adv.close()
    adv._http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response))
    assert await adv.likelihood_of_theft("material", CaseRef()) is None
    await adv.close()


# --- second_opinion ---


async def test_second_opinion_records_advice_only_when_advisor_answers():
    notes: list[dict] = []
    payer = Account("BC-1", "BCB", "PERSONAL", date(2022, 1, 1), (), ())
    payee = Account("NB-1", "NEON", "STUDENT", date(2022, 1, 1), (Month("2027-01", 20000, 0, 1),), (), owner="Rafi")
    stmt = [Entry("TX-1", NOW, True, 20000, "", "BC-1", "BCB", True)]

    async def get_account(acc_id: str) -> Account:
        return payer if acc_id == "BC-1" else payee

    async def note(kind: str, summary: str, **details):
        notes.append({"kind": kind, "summary": summary, **details})

    advisor = SimpleNamespace(likelihood_of_theft=AsyncMock(return_value=0.95))
    case = SimpleNamespace(
        ref=CaseRef(),
        ledger=SimpleNamespace(account=get_account, statement=AsyncMock(return_value=stmt)),
        callers=AsyncMock(return_value=[SimpleNamespace(body="my money was stolen")]),
        tools=SimpleNamespace(advisor=advisor),
        note=note,
    )
    assert await second_opinion(case, _theft(20_000)) == pytest.approx(0.95)  # type: ignore[arg-type]
    assert len(notes) == 1 and notes[0]["kind"] == "ADVICE" and notes[0]["result"] == "95% likely"

    notes.clear()
    advisor.likelihood_of_theft = AsyncMock(return_value=None)
    assert await second_opinion(case, _theft(20_000)) is None  # type: ignore[arg-type]
    assert notes == []


# --- ReleaseCase helpers ---


def test_bank_reason_truncates_at_500_chars():
    long_assessment = Assessment("NB-1", (Sign(1, "x" * 600),))
    reason = _bank_reason("because", long_assessment)
    assert len(reason) == 500
    assert reason.startswith("because. ")


async def test_release_story_fits_handles_missing_source_and_llm_fallback():
    payer = Account("DW-1", "DOEL", "BUSINESS", date(2020, 1, 1), (), (), owner="Karim Traders")
    current = Entry("TX-3", NOW, True, 45_000, "salary", "DW-1", "DOEL", False)
    earlier = [
        Entry("TX-1", NOW - timedelta(days=60), True, 45_000, "salary", "DW-1", "DOEL", True),
        Entry("TX-2", NOW - timedelta(days=30), True, 45_000, "salary", "DW-1", "DOEL", False),
    ]
    llm = SimpleNamespace(ask=AsyncMock(side_effect=LLMError("down")))
    case = SimpleNamespace(
        ref=CaseRef(),
        ledger=SimpleNamespace(account=AsyncMock(return_value=payer)),
        tools=SimpleNamespace(llm=llm),
    )
    rel = ReleaseCase(case)  # type: ignore[arg-type]

    # Missing source
    fits_none, why_none = await rel._story_fits(None, current, [*earlier, current])
    assert fits_none is False and "didn't say" in why_none

    # LLM down + 2 earlier payments -> fits=True
    fits_reg, _ = await rel._story_fits(Answer("ST-1", "salary", ()), current, [*earlier, current])
    assert fits_reg is True

    # LLM down + only 1 earlier payment -> fits=False
    fits_one, _ = await rel._story_fits(Answer("ST-1", "salary", ()), current, [earlier[0], current])
    assert fits_one is False
