"""Unit tests for bank freeze/release rules, fact normalization, police report checks, and picture helpers."""

from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import BaseModel

from app.cases import police_report
from app.cases.picture import (
    Picture,
    _judge_together,
    _sign_from_advice,
    _signs_from_report,
    regrets_own_payment,
)
from app.cases.search import Theft
from app.cases.suspicion import Assessment, Sign, Verdict
from app.cases.tracing import Holding, Movement, Trail
from app.engine.ledger import Transfer
from app.llm.client import LLMError
from app.llm.facts import CITY_TIME, AccountIds, Payment, squeeze
from app.llm.messages import MessageFacts
from app.llm.pdfs import FileFacts
from app.rules.library import FREEZE_RULES, ORDINARY_ACTIVITY, RELEASE_RULES
from app.rules.model import Evidence, FreezeRule

NOW = datetime.fromisoformat("2027-01-01T23:10:00+06:00")


# --- Bank Rules Library & FreezeRule ---


def test_library_covers_all_five_banks_for_freeze_release_and_ordinary_activity():
    banks = {"BCB", "DOEL", "NEON", "OHB", "SKY"}
    assert {rule.bank for rule in FREEZE_RULES} == banks
    assert {rule.bank for rule in RELEASE_RULES} == banks
    assert set(ORDINARY_ACTIVITY) == banks
    for bank, types in ORDINARY_ACTIVITY.items():
        assert {"STUDENT", "SALARY", "PERSONAL"} <= set(types), bank
        for activity in types.values():
            assert activity.month_in > 0 and activity.largest_payment > 0


def test_freeze_rule_thresholds_and_sources():
    by_doc = {rule.document: rule for rule in FREEZE_RULES}

    # BCB: approval strictly above 100,000; one request per case
    bcb = by_doc["BC-M04"]
    assert bcb.one_request_per_case is True
    assert bcb.sources == {"BC-M04"}
    assert Evidence.APPROVAL not in bcb.evidence_for(100_000)
    assert Evidence.APPROVAL in bcb.evidence_for(100_001)

    # DOEL: 50,000 cap per request
    assert by_doc["DW-C11"].most_per_request == 50_000

    # NEON permanent vs temporary
    nb_perm = by_doc["NB-M03"]
    assert Evidence.POLICE_REPORT not in nb_perm.evidence_for(25_000)
    assert Evidence.POLICE_REPORT in nb_perm.evidence_for(25_001)

    nb_temp = by_doc["NB-C14"]
    assert nb_temp.temporary is True and nb_temp.lasts_minutes == 30
    assert nb_temp.evidence_for(80_000) == frozenset({Evidence.TRACE, Evidence.STATEMENT})
    assert nb_temp.evidence_to_confirm(25_000) == frozenset({Evidence.TRACE})
    assert nb_temp.evidence_to_confirm(25_001) == frozenset({Evidence.TRACE, Evidence.POLICE_REPORT})

    # OHB: amended by OH-C07
    ohb = by_doc["OH-M05"]
    assert ohb.sources == {"OH-M05", "OH-C07"}
    assert ohb.evidence_for(10_000) == frozenset({Evidence.TRACE, Evidence.ACCOUNT_CHECK})

    # SKY: trace + statement, no night desk
    sky = by_doc["SK-M01"]
    assert sky.evidence_for(500_000) == frozenset({Evidence.TRACE, Evidence.STATEMENT})
    assert sky.channel_at(NOW) is None


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (23, 29, None),
        (23, 30, "NIGHT"),
        (0, 0, "NIGHT"),
        (5, 59, "NIGHT"),
        (6, 0, None),
        (14, 0, None),
    ],
)
def test_overnight_night_desk_channel_boundaries(hour: int, minute: int, expected: str | None):
    ohb = next(rule for rule in FREEZE_RULES if rule.document == "OH-M05")
    moment = datetime(2027, 1, 1, hour, minute, tzinfo=CITY_TIME)
    assert ohb.channel_at(moment) == expected


def test_daytime_channel_window_boundaries():
    rule = FreezeRule(
        document="TEST-1",
        bank="BCB",
        in_force_from=date(2026, 1, 1),
        evidence={Evidence.TRACE},
        night_desk_opens=time(9, 0),
        night_desk_closes=time(17, 0),
    )
    assert rule.channel_at(datetime(2027, 1, 1, 8, 59, tzinfo=CITY_TIME)) is None
    assert rule.channel_at(datetime(2027, 1, 1, 9, 0, tzinfo=CITY_TIME)) == "NIGHT"
    assert rule.channel_at(datetime(2027, 1, 1, 16, 59, tzinfo=CITY_TIME)) == "NIGHT"
    assert rule.channel_at(datetime(2027, 1, 1, 17, 0, tzinfo=CITY_TIME)) is None


# --- Facts Normalization ---


def test_squeeze_and_payment_validators_handle_bangla_digits_and_edge_values():
    assert squeeze("tx ৭৬৫–৪৩২১") == "TX7654321"
    assert squeeze("dw — 0042") == "DW0042"

    p = Payment(
        transfer_id="tx ৭৬৫-৪৩২১",
        amount=5000,
        direction="OUT",
        other_account="nb ১২৩৪",
        other_party="Mule",
        at="2027-01-01T23:05:00",
    )
    assert p.transfer_id == "TX-7654321"
    assert p.other_account == "NB-1234"
    assert p.at == datetime(2027, 1, 1, 23, 5, tzinfo=CITY_TIME)

    # Zero/negative Taka, invalid IDs, aware timezone preserved
    utc_time = datetime(2027, 1, 1, 17, 0, tzinfo=UTC)
    p_bad = Payment(
        transfer_id="none",
        amount=0,
        direction=None,
        other_account="BC-M04",  # Document ID, not account ID
        other_party=None,
        at=utc_time,
    )
    assert p_bad.transfer_id is None
    assert p_bad.amount is None
    assert p_bad.other_account is None
    assert p_bad.at == utc_time

    p_neg = Payment(transfer_id=None, amount=-100, direction=None, other_account="CASH", other_party=None, at=None)
    assert p_neg.amount is None
    assert p_neg.other_account is None


def test_account_ids_deduplicates_and_drops_invalid_values():
    class Box(BaseModel):
        accounts: AccountIds

    box = Box(accounts=["bc 1029", "BC-1029", "NB-M03", "CASH", "dw-০৪২"])
    assert box.accounts == ["BC-1029", "DW-042"]


# --- Police Report Verification ---


def _fake_case_for_report():
    notes: list[dict] = []

    async def note(kind: str, summary: str, **details):
        notes.append({"kind": kind, "summary": summary, **details})

    case = SimpleNamespace(
        run=SimpleNamespace(run_id="R-1"),
        ref=SimpleNamespace(),
        tools=SimpleNamespace(llm=AsyncMock(), city=SimpleNamespace(download=AsyncMock(return_value=b"%PDF"))),
        note=note,
    )
    return case, notes


def _sample_theft() -> Theft:
    t1 = Transfer("TX-1001", NOW, 30_000, "", "BC-1", "BCB", "NB-1", "NEON")
    t2 = Transfer("TX-1002", NOW, 20_000, "", "BC-1", "BCB", "DW-1", "DOEL")
    return Theft((t1, t2), victim=None)  # type: ignore[arg-type]


def _doc_facts(payments: list[Payment], *, unreadable: str | None = None) -> FileFacts:
    return FileFacts(
        kind="POLICE_REPORT",
        summary="GD copy",
        text="General Diary copy",
        accounts=[],
        payments=payments,
        names=[],
        reference="GD-42",
        dated="2027-01-01",
        unreadable=unreadable,
        gives_orders=False,
    )


async def test_police_report_matches_exact_ref_and_amount_with_no_doubt(monkeypatch):
    case, notes = _fake_case_for_report()
    p = Payment(transfer_id="TX-1001", amount=30_000, direction="OUT", other_account=None, other_party=None, at=None)
    monkeypatch.setattr(police_report, "read_pdf", AsyncMock(return_value=_doc_facts([p])))

    matched = await police_report.check_police_report(case, ({"id": "F-1", "url": "/v1/files/F-1"},), _sample_theft())
    assert matched == "F-1"
    assert notes[0]["reason"] == "It fits the bank's records"
    assert notes[0]["unsure"] is None


async def test_police_report_records_doubt_when_only_ref_or_only_amount_matches(monkeypatch):
    case, notes = _fake_case_for_report()
    ref_only = Payment(
        transfer_id="TX-1001", amount=99_999, direction=None, other_account=None, other_party=None, at=None
    )
    monkeypatch.setattr(police_report, "read_pdf", AsyncMock(return_value=_doc_facts([ref_only])))

    assert await police_report.check_police_report(case, ({"id": "F-1", "url": "/f/1"},), _sample_theft()) == "F-1"
    assert "amount on the report looks different" in notes[0]["unsure"]

    case2, notes2 = _fake_case_for_report()
    amt_only = Payment(
        transfer_id="TX-9999", amount=50_000, direction=None, other_account=None, other_party=None, at=None
    )
    monkeypatch.setattr(
        police_report, "read_pdf", AsyncMock(return_value=_doc_facts([amt_only], unreadable="blurry stamp"))
    )

    assert await police_report.check_police_report(case2, ({"id": "F-2", "url": "/f/2"},), _sample_theft()) == "F-2"
    assert "no transaction that we know" in notes2[0]["unsure"]
    assert "blurry stamp" in notes2[0]["unsure"]


async def test_police_report_rejects_mismatch_and_accepts_on_llm_error(monkeypatch):
    case, notes = _fake_case_for_report()
    wrong = Payment(transfer_id="TX-9999", amount=1_234, direction=None, other_account=None, other_party=None, at=None)
    monkeypatch.setattr(police_report, "read_pdf", AsyncMock(return_value=_doc_facts([wrong])))

    assert await police_report.check_police_report(case, ({"id": "F-BAD", "url": "/f/bad"},), _sample_theft()) is None
    assert notes[0]["reason"] == "It doesn't fit the bank's records"

    case_err, notes_err = _fake_case_for_report()
    monkeypatch.setattr(police_report, "read_pdf", AsyncMock(side_effect=LLMError("model down")))
    result = await police_report.check_police_report(case_err, ({"id": "F-ERR", "url": "/f/err"},), _sample_theft())
    assert result == "F-ERR"
    assert "Could not read F-ERR" in notes_err[0]["summary"]


# --- Picture Helpers ---


def _facts(**overrides) -> MessageFacts:
    base = {
        "language": "ENGLISH",
        "summary": "x",
        "wants": "REPORT_THEFT",
        "how": "NOT_THEM",
        "own_account": True,
        "accounts": [],
        "payments": [],
        "codes": [],
        "source_of_money": None,
        "question": None,
        "gives_orders": False,
    }
    return MessageFacts.model_validate({**base, **overrides})


def test_picture_report_and_advice_signs():
    assert regrets_own_payment(_facts(wants="UNDO_PAYMENT")) is True
    assert regrets_own_payment(_facts(how="BAD_PURCHASE")) is True
    assert regrets_own_payment(_facts(how="WRONG_ACCOUNT")) is True
    assert regrets_own_payment(_facts(how="WAS_TRICKED")) is False

    tx_with_memo = Transfer("TX-1", NOW, 10_000, "phone payment", "BC-1", "BCB", "NB-1", "NEON")
    tx_no_memo = Transfer("TX-2", NOW, 10_000, "", "BC-1", "BCB", "NB-1", "NEON")

    s_regret = _signs_from_report(_facts(how="BAD_PURCHASE"), tx_no_memo)
    assert s_regret[0].weight == -2 and s_regret[0].against_report is True

    s_memo = _signs_from_report(_facts(how="NOT_THEM"), tx_with_memo)
    assert s_memo[0].weight == -2 and "phone payment" in s_memo[0].text

    assert _signs_from_report(_facts(how="NOT_THEM"), tx_no_memo)[0].weight == 1
    assert _signs_from_report(_facts(how="WAS_TRICKED"), tx_with_memo)[0].weight == 1

    assert _sign_from_advice(0.95)[0].weight == 1
    assert _sign_from_advice(0.05)[0].weight == -1
    assert _sign_from_advice(0.5) == ()
    assert _sign_from_advice(None) == ()


def test_picture_judge_together_propagates_suspicion_downstream_and_to_accomplices():
    trail = Trail(
        movements=[
            Movement("TX-1", NOW, 50_000, "BC-1", "NB-1", "NEON"),
            Movement("TX-2", NOW + timedelta(minutes=1), 30_000, "BC-1", "DW-1", "DOEL"),
            Movement("TX-3", NOW + timedelta(minutes=2), 50_000, "NB-1", "SK-1", "SKY"),
        ],
        holdings={
            "NB-1": Holding("NB-1", "NEON", 0, ["TX-1"]),
            "DW-1": Holding("DW-1", "DOEL", 30_000, ["TX-2"]),
            "SK-1": Holding("SK-1", "SKY", 50_000, ["TX-3"]),
        },
    )
    alone = {
        "NB-1": Assessment("NB-1", (Sign(3, "clear mule"),)),
        "DW-1": Assessment("DW-1", (Sign(2, "borderline"),)),
        "SK-1": Assessment("SK-1", (Sign(2, "borderline downstream"),)),
    }
    judged = _judge_together(trail, alone)
    assert judged["DW-1"].verdict is Verdict.CRIMINAL
    assert "also paid NB-1" in judged["DW-1"].reasons
    assert judged["SK-1"].verdict is Verdict.CRIMINAL
    assert "came straight on from NB-1" in judged["SK-1"].reasons

    pic = Picture(trail, judged)
    assert pic.verdict("SK-1") is Verdict.CRIMINAL
    assert "NB-1" in pic.reasons(Verdict.CRIMINAL)
    assert pic.reasons(Verdict.HONEST) == ""
