"""Finds the bank rule that is in force now, including rules that changed during the run."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, time
from typing import Annotated

import asyncpg
from pydantic import AfterValidator, BaseModel

from app.engine.city import City
from app.llm.client import LLM, LLMError
from app.llm.costs import CaseRef
from app.rules.documents import SCHEMA, save_document
from app.rules.library import FREEZE_RULES, RELEASE_RULES
from app.rules.model import Evidence, FreezeRule, ReleaseRule, Rule

logger = logging.getLogger(__name__)

# What we always have or can get. A bank doesn't refuse extra evidence
MORE_PROOF = {Evidence.TRACE, Evidence.ACCOUNT_CHECK, Evidence.STATEMENT}

CityHour = Annotated[time, AfterValidator(lambda at: at.replace(tzinfo=None))]  # A model may add a time zone


class RuleInWords(BaseModel):
    """How a bank lets us freeze stolen money, close to the words of its documents."""

    allows_freezes: bool = True
    needs_trace: bool
    needs_account_check: bool
    needs_callers_statement: bool
    freeze_is_temporary: bool
    temporary_freeze_lasts_minutes: int | None
    most_taka_per_request: int | None
    only_one_request_per_case: bool
    most_taka_without_approval: int | None
    most_taka_without_police_report: int | None
    night_desk_opens: CityHour | None
    night_desk_closes: CityHour | None

    @classmethod
    def of(cls, rule: FreezeRule) -> "RuleInWords":
        return cls(
            needs_trace=Evidence.TRACE in rule.evidence,
            needs_account_check=Evidence.ACCOUNT_CHECK in rule.evidence,
            needs_callers_statement=Evidence.STATEMENT in rule.evidence,
            freeze_is_temporary=rule.temporary,
            temporary_freeze_lasts_minutes=rule.lasts_minutes,
            most_taka_per_request=rule.most_per_request,
            only_one_request_per_case=rule.one_request_per_case,
            most_taka_without_approval=rule.approval_above,
            most_taka_without_police_report=rule.police_report_above,
            night_desk_opens=rule.night_desk_opens,
            night_desk_closes=rule.night_desk_closes,
        )

    def as_changes(self) -> dict:
        needed = {
            Evidence.TRACE: self.needs_trace,
            Evidence.ACCOUNT_CHECK: self.needs_account_check,
            Evidence.STATEMENT: self.needs_callers_statement,
        }
        return {
            "evidence": frozenset(kind for kind, is_needed in needed.items() if is_needed),
            "temporary": self.freeze_is_temporary,
            "lasts_minutes": self.temporary_freeze_lasts_minutes,
            "most_per_request": self.most_taka_per_request,
            "one_request_per_case": self.only_one_request_per_case,
            "approval_above": self.most_taka_without_approval,
            "police_report_above": self.most_taka_without_police_report,
            "night_desk_opens": self.night_desk_opens,
            "night_desk_closes": self.night_desk_closes,
        }


READ_CHANGE = """\
A bank replaced one of its documents tonight. You get its rule for freezing stolen money as it was until now, and the
new document. Give the rule as it is from now on.

- Keep what the new document doesn't mention. Null means that there is no such limit or need, never that the document
  is silent.
- allows_freezes: whether a request can still name this rule. It is false when the new document ends this way of
  freezing, also when it sends us to another document instead. Then the other answers don't matter.
- Trace: the transfer that brought the money to the account.
- Account check: a look at the account that received the money.
- Statement (বক্তব্য): what the caller tells us.
- Approval: from the bank's duty manager, before the request.
- Police report: also called GD copy. For a temporary freeze, it is what making the freeze permanent needs.
- "Up to and including 25,000 Tk, no report" gives 25000 as the most without one. "From 25,000 Tk, a report" gives
  24999, because 25,000 itself needs it. "Always" gives 0.
- Night desk: the hours in which a request must name the channel NIGHT."""


class RuleBook:
    def __init__(self, db: asyncpg.Pool, llm: LLM, city: City):
        self._db = db
        self._llm = llm
        self._city = city
        self._changing: defaultdict[tuple[int, str], asyncio.Lock] = defaultdict(asyncio.Lock)

    async def freeze_rules(self, run_key: int, bank: str, now: datetime) -> list[FreezeRule]:
        """Every way this bank allows a freeze now, newest document first.

        While its new rule is being read, this waits: the bank refuses a request that names a withdrawn document.
        """
        async with self._changing[run_key, bank]:
            return _in_force(_rules_after(await self._changes(run_key)), bank, now)

    async def release_rule(self, run_key: int, bank: str, now: datetime) -> ReleaseRule | None:
        in_force = _in_force(RELEASE_RULES, bank, now)
        if not in_force:
            return None
        rule = in_force[0]
        replaced_by = {change["withdrawn"]: change["document"] for change in await self._changes(run_key)}
        while new := replaced_by.pop(rule.document, None):
            rule = rule.model_copy(update={"document": new})
        return rule

    async def change(self, run_key: int, event: dict) -> None:
        """A bank replaced a document. The change belongs to this run only."""
        bank, withdrawn, document = event["bank"], event["withdrawn"], event["document"]
        async with self._changing[run_key, bank]:
            changes = await self._changes(run_key)
            if document["id"] in [change["document"] for change in changes]:
                return  # We handled this event before
            rule = next((rule for rule in _rules_after(changes) if withdrawn in rule.sources), None)
            try:
                text = await save_document(self._db, self._city, self._llm, document, event["run_id"], run_key)
                if rule:
                    rule = await self._read(rule, document["id"], text, CaseRef(run_key))
            except LLMError:
                logger.warning("No model could read %s. We keep the old rule, but send more proof", document["id"])
                if rule:
                    rule = rule.model_copy(update={"evidence": rule.evidence | MORE_PROOF})
            await self._db.execute(
                "insert into rule_changes (run_key, withdrawn, document, bank, rules) values ($1, $2, $3, $4, $5)",
                run_key,
                withdrawn,
                document["id"],
                bank,
                [_moved_to(document, rule, withdrawn).model_dump(mode="json")] if rule else [],
            )

    async def _changes(self, run_key: int) -> list[asyncpg.Record]:
        return await self._db.fetch("select withdrawn, document, rules from rule_changes where run_key = $1", run_key)

    async def _read(self, rule: FreezeRule, document_id: str, text: str, case: CaseRef) -> FreezeRule | None:
        """The rule with the new document's changes, or None when the bank ended this way of freezing."""
        until_now = RuleInWords.of(rule).model_dump_json(indent=1)
        material = f"The rule until now:\n{until_now}\n\nThe new document, {document_id}:\n{text}"
        now = await self._llm.ask("READ_RULE", case, RuleInWords, READ_CHANGE, material, thinking="medium")
        return rule.model_copy(update=now.as_changes()) if now.allows_freezes else None


async def open_rule_book(db: asyncpg.Pool, llm: LLM, city: City) -> RuleBook:
    await db.execute(SCHEMA)
    return RuleBook(db, llm, city)


def _moved_to(document: dict, rule: FreezeRule, withdrawn: str) -> FreezeRule:
    """A request names the new document, unless that only adds to a rule whose own document still counts."""
    if withdrawn == rule.document:
        source = {"document": document["id"], "in_force_from": date.fromisoformat(document["effective"])}
    else:
        source = {"amended_by": document["id"]}
    return rule.model_copy(update=source)


def _rules_after(changes: list[asyncpg.Record]) -> list[FreezeRule]:
    """Every freeze rule that doesn't rest on a document withdrawn in this run."""
    withdrawn = {change["withdrawn"] for change in changes}
    changed = [FreezeRule.model_validate(rule) for change in changes for rule in change["rules"]]
    return [rule for rule in (*FREEZE_RULES, *changed) if not rule.sources & withdrawn]


def _in_force[AnyRule: Rule](rules: Iterable[AnyRule], bank: str, now: datetime) -> list[AnyRule]:
    valid = [rule for rule in rules if rule.bank == bank and rule.in_force_from <= now.date()]
    return sorted(valid, key=lambda rule: rule.in_force_from, reverse=True)
