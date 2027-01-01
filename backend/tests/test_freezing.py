"""A restart must never make us freeze more than the stolen money."""

from datetime import date, datetime
from types import SimpleNamespace

from app.cases.freezing import Freezer
from app.cases.picture import Picture
from app.cases.suspicion import Assessment, Sign
from app.cases.tracing import Holding, Trail
from app.engine.ledger import Account
from app.rules.library import FREEZE_RULES

NOW = datetime.fromisoformat("2027-01-01T23:16:00+06:00")
MULE = Account("NB-1", "NEON", "SALARY", date(2022, 1, 1), (), (), balance=23_325)


class FakeCase:
    """Remembers requests like the database does. The bank accepts everything."""

    now = NOW
    minutes_left = 30
    run = SimpleNamespace(run_key=1)

    def __init__(self, sent: dict[str, dict]):
        self.requests = dict(sent)
        self.held = []
        self.ledger = SimpleNamespace(account=self._account)
        self.tools = SimpleNamespace(rules=SimpleNamespace(freeze_rules=self._rules))

    async def _account(self, account_id: str) -> Account:
        return MULE

    async def _rules(self, run_key: int, bank: str, now: datetime):
        return [rule for rule in FREEZE_RULES if rule.document == "NB-M03"]

    async def sent_request(self, name: str) -> dict | None:
        return self.requests.get(name)

    async def act(self, name: str, request: dict) -> dict:
        self.requests.setdefault(name, request)
        return {"status": "ACCEPTED", "freeze_id": f"FZ {name}", "kind": "PERMANENT"}

    async def held_money(self):
        return self.held

    async def save_freeze(self, held) -> None:
        self.held.append(held)

    async def note(self, *args, **details) -> None:
        pass


def freezer(case: FakeCase) -> Freezer:
    trail = Trail(holdings={"NB-1": Holding("NB-1", "NEON", 18_000, ["TX-1"])})
    picture = Picture(trail, {"NB-1": Assessment("NB-1", (Sign(3, "a stranger paid it"),))})
    return Freezer(case, SimpleNamespace(statement_in_hand=None, report_in_hand=None), picture)


async def test_only_the_stolen_money_is_frozen():
    case = FakeCase(sent={})
    await freezer(case).secure("NB-1")
    assert [request["amount"] for request in case.requests.values()] == [18_000]


async def test_a_request_sent_before_a_restart_counts_with_its_own_amount(monkeypatch):
    earlier = {
        "type": "REQUEST_FREEZE",
        "account_id": "NB-1",
        "amount": 18_000,
        "basis": "NB-M03",
        "evidence": ["TX-1"],
    }
    case = FakeCase(sent={"freeze NB-1 1": earlier})
    monkeypatch.setitem(globals(), "MULE", Account(**{**vars(MULE), "balance": 5_325}))  # The bank already took it
    await freezer(case).secure("NB-1")
    assert [held.amount for held in case.held] == [18_000]
    assert list(case.requests) == ["freeze NB-1 1"]
