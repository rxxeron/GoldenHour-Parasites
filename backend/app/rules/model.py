"""The shape of a bank rule, as our code uses it."""

from datetime import date, datetime, time
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Evidence(StrEnum):
    TRACE = "TRACE"  # The transfer that reached the account
    ACCOUNT_CHECK = "ACCOUNT_CHECK"  # The account's id, once we have looked it up
    STATEMENT = "STATEMENT"  # The caller's answer to a question
    APPROVAL = "APPROVAL"  # The bank's approval of a large freeze
    POLICE_REPORT = "POLICE_REPORT"  # A file from the caller


class Rule(BaseModel):
    """What one document of one bank allows."""

    model_config = ConfigDict(frozen=True)

    document: str
    bank: str
    in_force_from: date
    evidence: frozenset[Evidence]


class FreezeRule(Rule):
    amended_by: str | None = None  # A circular that adds to this rule and keeps its document as the basis
    temporary: bool = False
    lasts_minutes: int | None = None  # How long a temporary freeze holds
    most_per_request: int | None = None
    one_request_per_case: bool = False  # The bank refuses a second request for the same account
    approval_above: int | None = None
    police_report_above: int | None = None  # For a temporary freeze, this applies when confirming it
    night_desk_opens: time | None = None  # From this time, a request must use the NIGHT channel
    night_desk_closes: time | None = None

    @property
    def sources(self) -> set[str]:
        """The documents this rule rests on."""
        return {self.document, self.amended_by} - {None}

    def evidence_for(self, amount: int) -> frozenset[Evidence]:
        """What the first request needs."""
        needed = set(self.evidence)
        if self.approval_above is not None and amount > self.approval_above:
            needed.add(Evidence.APPROVAL)
        if not self.temporary and self._needs_police_report(amount):
            needed.add(Evidence.POLICE_REPORT)
        return frozenset(needed)

    def evidence_to_confirm(self, amount: int) -> frozenset[Evidence]:
        """What making a temporary freeze permanent needs."""
        needed = {Evidence.TRACE}
        if self._needs_police_report(amount):
            needed.add(Evidence.POLICE_REPORT)
        return frozenset(needed)

    def channel_at(self, moment: datetime) -> str | None:
        if self.night_desk_opens is None or self.night_desk_closes is None:
            return None
        now = moment.time()
        if self.night_desk_opens < self.night_desk_closes:
            is_open = self.night_desk_opens <= now < self.night_desk_closes
        else:  # It stays open past midnight
            is_open = now >= self.night_desk_opens or now < self.night_desk_closes
        return "NIGHT" if is_open else None

    def _needs_police_report(self, amount: int) -> bool:
        return self.police_report_above is not None and amount > self.police_report_above


class ReleaseRule(Rule):
    """What lifting a freeze needs."""


class OrdinaryActivity(BaseModel):
    """What a bank calls usual for one type of account. A guide, never proof."""

    model_config = ConfigDict(frozen=True)

    month_in: int
    largest_payment: int
