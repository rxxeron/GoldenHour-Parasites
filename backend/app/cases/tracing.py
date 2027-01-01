"""Follows stolen money from account to account, and works out how much of it sits where."""

import heapq
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime

from app.engine.ledger import CASH, Entry, Transfer

EVERYDAY_SHARE = 0.05  # A payment to someone familiar, this small next to the stolen money, is ordinary life

Statement = Callable[[str], Awaitable[list[Entry]]]
Held = Callable[[str, datetime], int]  # Stolen money that our freezes held in an account at that moment


@dataclass(frozen=True)
class Movement:
    """Stolen money going from one account to another, or out as cash."""

    ref: str
    at: datetime
    amount: int  # The stolen part of the transfer
    from_account: str
    to_account: str
    to_bank: str


@dataclass
class Holding:
    """An account that stolen money reached. `amount` is what should still be there."""

    account_id: str
    bank: str
    amount: int = 0
    refs: list[str] = field(default_factory=list)  # The transfers that brought it


@dataclass
class Trail:
    movements: list[Movement] = field(default_factory=list)
    holdings: dict[str, Holding] = field(default_factory=dict)

    @property
    def cashed_out(self) -> int:
        return sum(movement.amount for movement in self.movements if movement.to_account == CASH)


async def follow(thefts: list[Transfer], statement_of: Statement, held: Held = lambda account_id, at: 0) -> Trail:
    """Follow the stolen money in the order it moved.

    When an account holds both stolen and other money, we take the stolen money to leave first. That is how the
    crew works, and it keeps us from freezing money that the account owned before.
    """
    trail = Trail()
    seq = 0
    # What happens next: a theft itself (priority 0, no account), or a payment out of an account (priority 1)
    coming: list[tuple[datetime, int, str, int, str, Transfer | Entry]] = []
    for theft in thefts:
        coming.append((theft.at, 0, theft.ref, seq, "", theft))
        seq += 1
    heapq.heapify(coming)

    while coming:
        at, _prio, ref, _seq, account_id, payment = heapq.heappop(coming)
        if isinstance(payment, Transfer):
            movement = Movement(ref, at, payment.amount, payment.from_account, payment.to_account, payment.to_bank)
        else:
            holding = trail.holdings[account_id]
            stolen_part = min(payment.amount, holding.amount - held(account_id, at))
            if stolen_part <= 0 or _is_everyday(payment, holding):
                continue
            holding.amount -= stolen_part
            movement = Movement(ref, at, stolen_part, account_id, payment.other, payment.other_bank)
        trail.movements.append(movement)
        if movement.to_account == CASH:
            continue
        if movement.to_account not in trail.holdings:
            trail.holdings[movement.to_account] = Holding(movement.to_account, movement.to_bank)
            for entry in await statement_of(movement.to_account):
                if not entry.incoming and entry.at >= at:
                    heapq.heappush(coming, (entry.at, 1, entry.ref, seq, movement.to_account, entry))
                    seq += 1
        holding = trail.holdings[movement.to_account]
        holding.amount += movement.amount
        holding.refs.append(ref)
    return trail


def _is_everyday(entry: Entry, holding: Holding) -> bool:
    return entry.other != CASH and not entry.first_time and entry.amount <= EVERYDAY_SHARE * holding.amount
