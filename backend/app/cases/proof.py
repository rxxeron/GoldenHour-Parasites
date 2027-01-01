"""What a victim can give us: answers, which count as statements, and a police report."""

import asyncio

from app.cases.casefile import Answer, CaseFile
from app.cases.police_report import check_police_report
from app.cases.search import Theft
from app.rules.library import FREEZE_RULES

ANY_BANK_WANTS_REPORT_ABOVE = min(rule.police_report_above for rule in FREEZE_RULES if rule.police_report_above)
STATEMENTS = ("HOW_IT_HAPPENED", "AMOUNT_AND_TIME", "RECENT_ACTIVITY")


class Proof:
    def __init__(self, case: CaseFile, theft: Theft):
        self._case = case
        self._theft = theft
        self._answers: dict[str, asyncio.Task[Answer | None]] = {}
        self._report: asyncio.Task[str | None] | None = None

    def ask_at_once(self) -> None:
        """An answer takes 5 minutes, and some banks need one before they freeze. So ask before we need it."""
        for info in STATEMENTS[:2]:
            self._ask(info)
        if self._theft.total > ANY_BANK_WANTS_REPORT_ABOVE:
            self._ask_for_report()

    def stop(self) -> None:
        for task in (*self._answers.values(), *filter(None, [self._report])):
            task.cancel()

    async def story(self) -> Answer | None:
        """How it happened, in the caller's words."""
        return await self._ask(STATEMENTS[0])

    async def statement(self) -> str | None:
        """Any answer of the caller counts as a statement."""
        for info in STATEMENTS:
            if answer := await self._ask(info):
                return answer.evidence_id
        return None

    @property
    def statement_in_hand(self) -> str | None:
        answers = [_result(task) for task in self._answers.values()]
        return next((answer.evidence_id for answer in answers if answer), None)

    @property
    def report_in_hand(self) -> str | None:
        return _result(self._report) if self._report else None

    async def police_report(self) -> str | None:
        """The report's file, if the caller gets one and it fits our records."""
        return await self._ask_for_report()

    async def police_report_within(self, minutes: float) -> str | None:
        """Wait for the report, but only for some city minutes."""
        report = self._ask_for_report()
        seconds = self._case.tools.clock.real_seconds(self._case.run.run_key, min(minutes, self._case.minutes_left))
        await asyncio.wait({report}, timeout=seconds)
        return self.report_in_hand

    def _ask(self, info: str) -> asyncio.Task[Answer | None]:
        if info not in self._answers:
            self._answers[info] = asyncio.create_task(self._case.ask(info, self._theft.victim.message_id))
        return self._answers[info]

    def _ask_for_report(self) -> asyncio.Task[str | None]:
        if self._report is None:
            self._report = asyncio.create_task(self._get_report())
        return self._report

    async def _get_report(self) -> str | None:
        answer = await self._case.ask("POLICE_REPORT", self._theft.victim.message_id)
        return await check_police_report(self._case, answer.files, self._theft) if answer else None


def _result[Result](task: asyncio.Task[Result | None]) -> Result | None:
    """What a task found, if it has finished well."""
    if not task.done() or task.cancelled() or task.exception():
        return None
    return task.result()
