"""Judges an account that stolen money reached: does it look like the crew's, or like an honest person's?

Every sign comes from the city's own notices (CN-03, BC-C08) and the banks' manuals. They all warn that one sign proves
nothing, so signs are weighed together, and signs of an honest life count against suspicion.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from app.engine.ledger import Account, Entry
from app.rules.model import OrdinaryActivity

ENOUGH_TO_FREEZE = 3
TONIGHT = timedelta(hours=24)
SOON = timedelta(minutes=60)
SIZABLE = 1_000  # Taka. Smaller payments are everyday noise


class Verdict(StrEnum):
    CRIMINAL = "CRIMINAL"
    UNSURE = "UNSURE"
    HONEST = "HONEST"


@dataclass(frozen=True)
class Sign:
    weight: int  # Above zero points to the crew, below zero to an honest owner
    text: str
    against_report: bool = False  # It speaks against the theft itself, not only for the account
    name: str | None = None  # Set when the sign describes the account, so that similar accounts can be found


@dataclass(frozen=True)
class Assessment:
    account_id: str
    signs: tuple[Sign, ...]

    @property
    def score(self) -> int:
        return sum(sign.weight for sign in self.signs)

    @property
    def verdict(self) -> Verdict:
        if self.score >= ENOUGH_TO_FREEZE:
            return Verdict.CRIMINAL
        return Verdict.UNSURE if self.score > 0 else Verdict.HONEST

    @property
    def reasons(self) -> str:
        return "; ".join(sign.text for sign in self.signs)


def assess(
    account: Account, statement: list[Entry], payment_ref: str, usual: OrdinaryActivity | None, now: datetime
) -> Assessment:
    payment = next((entry for entry in statement if entry.ref == payment_ref), None)
    tonight = [entry for entry in statement if entry.at > now - TONIGHT]
    signs = [
        *([] if payment is None else _dealings_with_payer(payment)),
        *([] if payment is None else _size_of_payment(account, payment, usual)),
        *_busier_than_usual(account, tonight, usual),
        *_strangers(account, statement, tonight),
        *_leaves_at_once(tonight),
        *_sim_change(account, now),
        *_steady_business(account, tonight),
    ]
    return Assessment(account.id, tuple(signs))


def _dealings_with_payer(payment: Entry) -> list[Sign]:
    if payment.first_time:
        return [Sign(1, "the payer had never paid this account before", name="NEW_PAYER")]
    return [
        Sign(
            -3, "the payer and this account have dealt with each other before", against_report=True, name="KNOWN_PAYER"
        )
    ]


def _size_of_payment(account: Account, payment: Entry, usual: OrdinaryActivity | None) -> list[Sign]:
    if usual and payment.amount > usual.largest_payment:
        return [
            Sign(
                1,
                f"{payment.amount:,} Tk at once is more than the {usual.largest_payment:,} Tk "
                f"that is usual for a {account.type.lower()} account",
                name="LARGE_PAYMENT",
            )
        ]
    return []


def _usual_month(account: Account) -> int:
    past = [month.money_in for month in account.months[1:] if month.money_in]
    return sum(past) // len(past) if past else 0


def _busier_than_usual(account: Account, tonight: list[Entry], usual: OrdinaryActivity | None = None) -> list[Sign]:
    received = sum(entry.amount for entry in tonight if entry.incoming)
    usual_month = _usual_month(account) or (usual.month_in if usual else 0)
    signs = []
    if usual_month > 0 and received >= 2 * usual_month:
        weight = 2 if received >= 4 * usual_month else 1
        text = f"it received {received:,} Tk tonight, and a usual month is {usual_month:,} Tk"
        signs.append(Sign(weight, text, name="BUSIER_THAN_USUAL"))
    if _months_asleep(account) >= 2:
        signs.append(Sign(1, "it had not been used for months before tonight", name="WAS_ASLEEP"))
    return signs


def _months_asleep(account: Account) -> int:
    """Whole months without a transfer, right before this one."""
    if len(account.months) < 2:
        return 0
    try:
        (this_year, this_month), (last_year, last_month) = (
            tuple(map(int, month.month.split("-"))) for month in account.months[:2]
        )
    except ValueError:
        return 0
    return (this_year - last_year) * 12 + this_month - last_month - 1


def _strangers(account: Account, statement: list[Entry], tonight: list[Entry]) -> list[Sign]:
    """Several first-time payers in one night, for someone who doesn't usually meet strangers."""

    def from_strangers(entries: list[Entry]) -> int:
        return sum(entry.incoming and entry.first_time and entry.amount >= SIZABLE for entry in entries)

    new_tonight = from_strangers(tonight)
    earlier = from_strangers(statement) - new_tonight
    if new_tonight >= 3 and new_tonight > earlier / max(len(account.months) - 1, 1):
        return [Sign(2, f"{new_tonight} people paid it for the first time tonight", name="MANY_STRANGERS")]
    return []


def _leaves_at_once(tonight: list[Entry]) -> list[Sign]:
    for arrival in (entry for entry in tonight if entry.incoming and entry.amount >= SIZABLE):
        left = sum(
            entry.amount for entry in tonight if not entry.incoming and arrival.at <= entry.at <= arrival.at + SOON
        )
        if left >= 0.8 * arrival.amount:
            return [Sign(2, "money that arrived tonight left again within the hour", name="LEFT_AT_ONCE")]
    return []


def _sim_change(account: Account, now: datetime) -> list[Sign]:
    if account.sim_changed and now - account.sim_changed < timedelta(days=7):
        return [Sign(1, "its SIM was changed in the last week", name="NEW_SIM")]
    return []


def _steady_business(account: Account, tonight: list[Entry]) -> list[Sign]:
    """A shop or agent with regular months behind it, and no more than that tonight."""
    past = [month.money_in for month in account.months[1:]]
    received = sum(entry.amount for entry in tonight if entry.incoming)
    if account.type in ("BUSINESS", "AGENT") and len(past) >= 4 and min(past) > 0 and received <= max(past):
        text = f"a {account.type.lower()} account with {len(past)} steady months behind it"
        return [Sign(-3, text, name="STEADY_BUSINESS")]
    return []
