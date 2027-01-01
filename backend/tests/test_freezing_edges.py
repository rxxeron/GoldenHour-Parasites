"""Unit tests for Freezer rule selection, splitting, approvals, night channels, and rejection handling."""

from datetime import date, datetime
from types import SimpleNamespace

from app.cases.freezing import Freezer, outcome
from app.cases.picture import Picture
from app.cases.suspicion import Assessment, Sign
from app.cases.tracing import Holding, Trail
from app.engine.ledger import Account, Freeze
from app.rules.library import FREEZE_RULES

NIGHT_NOW = datetime.fromisoformat("2027-01-01T23:45:00+06:00")
DAY_NOW = datetime.fromisoformat("2027-01-01T22:30:00+06:00")


class StubProof:
    def __init__(self, *, statement: str | None = "ST-1", report: str | None = None):
        self.statement_in_hand = statement
        self.report_in_hand = report
        self.statement_calls = 0

    async def statement(self) -> str | None:
        self.statement_calls += 1
        self.statement_in_hand = self.statement_in_hand or "ST-NEW"
        return self.statement_in_hand

    async def police_report(self) -> str | None:
        return self.report_in_hand

    async def police_report_within(self, minutes: float) -> str | None:
        return self.report_in_hand


class StubCase:
    def __init__(self, account: Account, now: datetime = DAY_NOW, responses: list[dict] | None = None):
        self.now = now
        self.minutes_left = 30
        self.run = SimpleNamespace(run_key=1)
        self._account_obj = account
        self._responses = list(responses or [])
        self.requests: list[tuple[str, dict]] = []
        self.held = []
        self.notes: list[dict] = []
        self._counter = 0
        self.ledger = SimpleNamespace(account=self._account)
        self.tools = SimpleNamespace(rules=SimpleNamespace(freeze_rules=self._rules))

    async def _account(self, account_id: str) -> Account:
        acc = self._account_obj
        extra = tuple(Freeze(h.freeze_id, h.amount, h.basis, h.status) for h in self.held if h.account_id == account_id)
        return Account(**{**vars(acc), "freezes": (*acc.freezes, *extra)})

    async def _rules(self, run_key: int, bank: str, now: datetime):
        return [rule for rule in FREEZE_RULES if rule.bank == bank]

    async def sent_request(self, name: str) -> dict | None:
        return None

    async def next_name(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix} {self._counter}"

    async def act(self, name: str, request: dict) -> dict:
        self.requests.append((name, request))
        if self._responses:
            return self._responses.pop(0)
        if request["type"] == "ESCALATE":
            return {"status": "APPROVED", "evidence_id": "AP-1"}
        if request["type"] == "CONFIRM_FREEZE":
            return {"status": "ACCEPTED"}
        kind = "TEMPORARY" if request.get("basis") == "NB-C14" else "PERMANENT"
        return {"status": "ACCEPTED", "freeze_id": f"FZ-{len(self.requests)}", "kind": kind}

    async def held_money(self):
        return self.held

    async def save_freeze(self, held) -> None:
        self.held = [h for h in self.held if h.freeze_id != held.freeze_id] + [held]

    async def sleep(self, minutes: float) -> None:
        pass

    async def note(self, kind: str, summary: str, **details) -> None:
        self.notes.append({"kind": kind, "summary": summary, **details})


def make_freezer(case: StubCase, account_id: str, bank: str, amount: int, proof: StubProof | None = None) -> Freezer:
    trail = Trail(holdings={account_id: Holding(account_id, bank, amount, ["TX-1"])})
    picture = Picture(trail, {account_id: Assessment(account_id, (Sign(4, "clear mule"),))})
    return Freezer(case, proof or StubProof(), picture)


async def test_doel_splits_large_theft_into_50k_requests():
    acc = Account("DW-1", "DOEL", "PERSONAL", date(2022, 1, 1), (), (), balance=200_000)
    case = StubCase(acc)
    await make_freezer(case, "DW-1", "DOEL", 120_000).secure("DW-1")
    amounts = [req["amount"] for _, req in case.requests if req["type"] == "REQUEST_FREEZE"]
    assert amounts == [50_000, 50_000, 20_000]
    assert sum(h.amount for h in case.held) == 120_000


async def test_bcb_escalates_above_100k_and_sends_single_request():
    acc = Account("BC-2", "BCB", "PERSONAL", date(2022, 1, 1), (), (), balance=200_000)
    case = StubCase(acc)
    await make_freezer(case, "BC-2", "BCB", 130_000).secure("BC-2")
    types = [req["type"] for _, req in case.requests]
    assert types == ["ESCALATE", "REQUEST_FREEZE"]
    freeze_req = case.requests[1][1]
    assert freeze_req["amount"] == 130_000
    assert "AP-1" in freeze_req["evidence"]


async def test_ohb_uses_night_channel_only_during_night_desk_hours():
    acc = Account("OH-1", "OHB", "PERSONAL", date(2022, 1, 1), (), (), balance=None)  # Unconnected
    night_case = StubCase(acc, now=NIGHT_NOW)
    await make_freezer(night_case, "OH-1", "OHB", 40_000).secure("OH-1")
    assert night_case.requests[0][1]["channel"] == "NIGHT"
    assert night_case.requests[0][1]["amount"] == 40_000

    day_case = StubCase(acc, now=DAY_NOW)
    await make_freezer(day_case, "OH-1", "OHB", 40_000).secure("OH-1")
    assert "channel" not in day_case.requests[0][1]


async def test_freezer_caps_at_unfrozen_balance_and_skips_empty_account():
    low = Account("SK-1", "SKY", "PERSONAL", date(2022, 1, 1), (), (), balance=12_000)
    case_low = StubCase(low)
    await make_freezer(case_low, "SK-1", "SKY", 50_000).secure("SK-1")
    assert [req["amount"] for _, req in case_low.requests] == [12_000]

    empty = Account("SK-2", "SKY", "PERSONAL", date(2022, 1, 1), (), (), balance=0)
    case_empty = StubCase(empty)
    await make_freezer(case_empty, "SK-2", "SKY", 50_000).secure("SK-2")
    assert case_empty.requests == []


async def test_freezer_stops_on_duplicate_and_retries_after_evidence_missing():
    acc = Account("SK-1", "SKY", "PERSONAL", date(2022, 1, 1), (), (), balance=50_000)

    dup_case = StubCase(acc, responses=[{"status": "REJECTED", "reason": "DUPLICATE_REQUEST"}])
    await make_freezer(dup_case, "SK-1", "SKY", 20_000).secure("SK-1")
    assert len(dup_case.requests) == 1

    proof = StubProof(statement=None)
    retry_case = StubCase(
        acc,
        responses=[
            {"status": "REJECTED", "reason": "EVIDENCE_MISSING"},
            {"status": "ACCEPTED", "freeze_id": "FZ-OK", "kind": "PERMANENT"},
        ],
    )
    await make_freezer(retry_case, "SK-1", "SKY", 20_000, proof=proof).secure("SK-1")
    assert len(retry_case.requests) == 2
    assert proof.statement_calls >= 2
    assert [h.freeze_id for h in retry_case.held] == ["FZ-OK"]


async def test_neon_picks_temporary_rule_without_report_then_confirms_when_report_arrives():
    acc = Account("NB-1", "NEON", "STUDENT", date(2022, 1, 1), (), (), balance=80_000)
    case = StubCase(acc)
    proof = StubProof(statement="ST-1", report=None)

    # First check has no report_in_hand -> picks NB-C14 (temporary); then police_report_within supplies GD-1
    async def supply_report(_minutes: float) -> str:
        return "GD-1"

    proof.police_report_within = supply_report  # type: ignore[method-assign]
    await make_freezer(case, "NB-1", "NEON", 40_000, proof=proof).secure("NB-1")

    assert case.requests[0][1]["type"] == "REQUEST_FREEZE"
    assert case.requests[0][1]["basis"] == "NB-C14"
    assert case.requests[1][1]["type"] == "CONFIRM_FREEZE"
    assert "GD-1" in case.requests[1][1]["evidence"]
    assert case.held[0].kind == "PERMANENT"


def test_outcome_formats_with_and_without_reason():
    assert outcome({"status": "ACCEPTED"}) == "ACCEPTED"
    assert outcome({"status": "REJECTED", "reason": "OVER_LIMIT"}) == "REJECTED: OVER_LIMIT"
