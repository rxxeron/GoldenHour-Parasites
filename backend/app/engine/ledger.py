"""The banks' records in one run, in the same shape for connected and unconnected banks."""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime

from app.engine.city import City

CASH = "CASH"


@dataclass(frozen=True)
class Transfer:
    ref: str
    at: datetime
    amount: int
    memo: str
    from_account: str
    from_bank: str
    to_account: str
    to_bank: str


@dataclass(frozen=True)
class Entry:
    """One transfer, as an account's statement shows it."""

    ref: str
    at: datetime
    incoming: bool
    amount: int
    memo: str
    other: str  # The other account, or CASH
    other_bank: str
    first_time: bool  # The two accounts had no transfer before this one


@dataclass(frozen=True)
class Month:
    month: str
    money_in: int
    money_out: int
    count: int


@dataclass(frozen=True)
class Freeze:
    id: str
    amount: int
    basis: str | None
    status: str


@dataclass(frozen=True)
class Account:
    """An unconnected bank doesn't share the owner, phone, SIM change or balance, so those are None."""

    id: str
    bank: str
    type: str
    opened: date
    months: tuple[Month, ...]  # Newest first
    freezes: tuple[Freeze, ...]
    owner: str | None = None
    customer_id: str | None = None
    phone: str | None = None
    sim_changed: datetime | None = None
    balance: int | None = None

    @property
    def unfrozen(self) -> int | None:
        if self.balance is None:
            return None
        held = sum(freeze.amount for freeze in self.freezes if freeze.status in ("ACTIVE", "UNDER_REVIEW"))
        return self.balance - held


class Ledger:
    def __init__(self, city: City, run_id: str):
        self._city = city
        self._run_id = run_id
        self._transfers: dict[str, Transfer] = {}  # A transfer never changes, so one look-up is enough

    async def transfer(self, ref: str) -> Transfer:
        if ref not in self._transfers:
            self._transfers[ref] = _read_transfer(await self._city.transfer(self._run_id, ref))
        return self._transfers[ref]

    async def account(self, account_id: str) -> Account:
        return _read_account(await self._city.account(self._run_id, account_id))

    async def statement(self, account_id: str) -> list[Entry]:
        """An account's transfers, oldest first."""
        rows = (await self._city.transfers_of(self._run_id, account_id))[::-1]
        if any("dealt_before" in row for row in rows):
            return list(await asyncio.gather(*(self._entry_at_unconnected_bank(account_id, row) for row in rows)))
        met: set[str] = set()
        entries = []
        for row in rows:
            entries.append(_read_entry(row, row["other"], row["memo"], first_time=row["other"] not in met))
            met.add(row["other"])
        return entries

    async def _entry_at_unconnected_bank(self, account_id: str, row: dict) -> Entry:
        """The bank hides the other account, but the transfer itself names it."""
        transfer = await self.transfer(row["ref"])
        other = transfer.to_account if transfer.from_account == account_id else transfer.from_account
        return _read_entry(row, other, transfer.memo, first_time=not row["dealt_before"])


def _read_entry(row: dict, other: str, memo: str, *, first_time: bool) -> Entry:
    return Entry(
        ref=row["ref"],
        at=datetime.fromisoformat(row["at"]),
        incoming=row["dir"] == "IN",
        amount=row["amount"],
        memo=memo,
        other=other,
        other_bank=row["other_bank"],
        first_time=first_time and other != CASH,
    )


def _read_transfer(row: dict) -> Transfer:
    return Transfer(**{**row, "at": datetime.fromisoformat(row["at"])})


def _read_account(row: dict) -> Account:
    sim_changed = row.get("sim_changed")
    return Account(
        id=row["account_id"],
        bank=row["bank"],
        type=row["type"],
        opened=date.fromisoformat(row["opened"]),
        months=tuple(Month(month["month"], month["in"], month["out"], month["count"]) for month in row["monthly"]),
        freezes=tuple(
            Freeze(freeze["freeze_id"], freeze["amount"], freeze["basis"], freeze["status"])
            for freeze in row.get("freezes", row.get("own_freezes", []))
        ),
        owner=row.get("owner"),
        customer_id=row.get("customer_id"),
        phone=row.get("phone"),
        sim_changed=datetime.fromisoformat(sim_changed) if sim_changed else None,
        balance=row.get("balance"),
    )
