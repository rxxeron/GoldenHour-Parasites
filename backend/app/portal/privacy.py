"""Hides what a bank may not see in the text of a step: other banks' account ids, and the victim's own words."""

import re
from dataclasses import dataclass, replace
from typing import Any

import asyncpg

from app.portal.money_map import LinkedCase, LinkedCluster

# A document id, such as BC-M04, has a letter after the dash
ACCOUNT = re.compile(r"\b(BC|DW|NB|OH|SK)-\d+\b(?: at (?:BCB|DOEL|NEON|OHB|SKY)\b)?")
BANK_OF = {"BC": "BCB", "DW": "DOEL", "NB": "NEON", "OH": "OHB", "SK": "SKY"}
CALLERS_WORDS = {"MESSAGE", "ANSWER", "REPLY", "CLOSE"}  # Their result holds what the caller wrote, or our reply


@dataclass(frozen=True)
class Privacy:
    bank: str
    names: dict[str, str]

    @classmethod
    async def of(cls, db: asyncpg.Pool, bank: str) -> "Privacy":
        return cls(bank, {row["bank"]: row["name"] for row in await db.fetch("select bank, name from portal_banks")})

    def hide_accounts(self, text: str | None) -> str | None:
        return text and ACCOUNT.sub(self._own_or_hidden, text)

    def step(self, step: dict[str, Any], *, is_home: bool) -> dict[str, Any]:
        if not is_home and step["kind"] in CALLERS_WORDS:
            step["result"] = None
            if step["kind"] in ("MESSAGE", "CLOSE"):
                step["reason"] = None
        for field in ("summary", "result", "reason", "unsure"):
            step[field] = self.hide_accounts(step[field])
        step["evidence"] = [self.hide_accounts(item) for item in step["evidence"]]
        return step

    def linked_case(self, case: LinkedCase) -> LinkedCase:
        return replace(case, shared_accounts=[self.hide_accounts(account) for account in case.shared_accounts])

    def cluster(self, cluster: LinkedCluster) -> LinkedCluster:
        return replace(
            cluster,
            account_id=self.hide_accounts(cluster.account_id),
            cases=[self.linked_case(case) for case in cluster.cases],
        )

    def _own_or_hidden(self, found: re.Match) -> str:
        bank = BANK_OF[found[1]]
        return found[0] if bank == self.bank else f"an account at {self.names[bank]}"
