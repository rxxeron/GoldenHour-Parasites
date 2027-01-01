"""Finds the bank rule that is in force now, including rules that changed during the run."""

import logging
from datetime import date, datetime

import asyncpg
from pydantic import BaseModel

from app.llm.client import Llm, LlmUnavailable, Purpose
from app.rules.library import FREEZE_RULES, RELEASE_RULES
from app.rules.model import Evidence, FreezeRule, ReleaseRule, Rule

logger = logging.getLogger(__name__)


class ChangedRule(BaseModel):
    """What a bank's new document says about freezing money. Null means that it doesn't say."""

    allows_freezes: bool
    needs_trace: bool
    needs_account_check: bool
    needs_callers_statement: bool
    freeze_is_temporary: bool
    temporary_freeze_lasts_minutes: int | None
    most_taka_per_request: int | None
    approval_needed_above_taka: int | None
    police_report_needed_above_taka: int | None
    only_one_request_per_case: bool


READ_RULE = (
    "Read this new document of a bank and fill in what it says about freezing stolen money. 'Trace' is the transfer "
    "that reached the account. 'Account check' is a look at the receiving account. 'Statement' (বক্তব্য) is what the "
    "caller tells us. 'Police report' is also called GD copy."
)


class RuleBook:
    def __init__(self, db: asyncpg.Pool, llm: Llm):
        self._db = db
        self._llm = llm

    async def freeze_rules(self, run_key: int, bank: str, now: datetime) -> list[FreezeRule]:
        """Every way this bank allows a freeze now, newest document first."""
        rows = await self._db.fetch("select withdrawn, rules from rule_changes where run_key = $1", run_key)
        withdrawn = {row["withdrawn"] for row in rows}
        changed = [FreezeRule.model_validate(rule) for row in rows for rule in row["rules"]]
        return _in_force([*FREEZE_RULES, *changed], bank, now, withdrawn)

    async def release_rule(self, run_key: int, bank: str, now: datetime) -> ReleaseRule:
        return _in_force(RELEASE_RULES, bank, now, set())[0]

    async def change(self, run_key: int, event: dict) -> None:
        """A bank replaced a document. The change belongs to this run only."""
        document = event["document"]
        before = next((rule for rule in FREEZE_RULES if rule.document == event["withdrawn"]), None)
        rules = [] if before is None else [await self._read(run_key, event["bank"], document, before)]
        await self._db.execute(
            """insert into rule_changes (run_key, withdrawn, document, bank, rules) values ($1, $2, $3, $4, $5)
               on conflict do nothing""",
            run_key,
            event["withdrawn"],
            document["id"],
            event["bank"],
            [rule.model_dump(mode="json") for rule in rules],
        )

    async def _read(self, run_key: int, bank: str, document: dict, before: FreezeRule) -> FreezeRule:
        in_force = {"document": document["id"], "in_force_from": date.fromisoformat(document["effective"])}
        try:
            new = await self._llm.read(
                ChangedRule, READ_RULE, document["body"] or "", Purpose("read a changed rule", run_key)
            )
        except LlmUnavailable:
            # Ask for more proof than before rather than less: a bank doesn't refuse extra evidence.
            strict = before.evidence | {Evidence.TRACE, Evidence.ACCOUNT_CHECK, Evidence.STATEMENT}
            return before.model_copy(update={**in_force, "evidence": frozenset(strict)})
        wanted = {
            Evidence.TRACE: new.needs_trace,
            Evidence.ACCOUNT_CHECK: new.needs_account_check,
            Evidence.STATEMENT: new.needs_callers_statement,
        }
        return before.model_copy(
            update={
                **in_force,
                "evidence": frozenset(kind for kind, needed in wanted.items() if needed),
                "temporary": new.freeze_is_temporary,
                "lasts_minutes": new.temporary_freeze_lasts_minutes,
                "most_per_request": new.most_taka_per_request,
                "approval_above": new.approval_needed_above_taka,
                "police_report_above": new.police_report_needed_above_taka,
                "one_request_per_case": new.only_one_request_per_case,
            }
        )


def _in_force[AnyRule: Rule](
    rules: list[AnyRule] | tuple[AnyRule, ...], bank: str, now: datetime, withdrawn: set[str]
) -> list[AnyRule]:
    valid = [
        rule
        for rule in rules
        if rule.bank == bank and rule.in_force_from <= now.date() and rule.document not in withdrawn
    ]
    return sorted(valid, key=lambda rule: rule.in_force_from, reverse=True)
