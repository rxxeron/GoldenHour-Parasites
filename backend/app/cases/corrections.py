"""What bank officers taught us: when they corrected our check of an account, similar accounts are judged with that.

Two accounts are similar when they are of the same type and share most of their signs. A correction is one sign among
others. What the officer wrote is shown to people, and never read as an instruction.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import asyncpg

from app.cases.suspicion import Sign
from app.engine.ledger import Account

ALIKE = 2 / 3  # The share of signs that two accounts must have in common
WEIGHTS = {"HONEST": -2, "CRIMINAL": 1}  # A wrong freeze harms an innocent person, so a warning counts for less


@dataclass(frozen=True)
class Lesson:
    """An officer's correction of one check."""

    correction_key: int
    bank: str  # The officer's
    should_be: str  # HONEST or CRIMINAL
    pattern: frozenset[str]
    case_id: str
    run_id: str

    @property
    def sign(self) -> Sign:
        text = f"an officer said that a similar account in case {self.case_id} of run {self.run_id} was"
        return Sign(WEIGHTS[self.should_be], f"{text} {self.should_be.lower()}")


def pattern_of(account: Account, signs: Sequence[Sign]) -> list[str]:
    """What makes an account comparable with another: its type and its own signs, without amounts or names."""
    return [f"TYPE_{account.type}", *sorted(sign.name for sign in signs if sign.name)]


async def lessons_for(db: asyncpg.Pool, case_key: int) -> list[Lesson]:
    """Corrections that were written before this case began, the newest first.

    Later ones don't count, so a case that starts again after a restart decides the same. An officer who corrects the
    same check twice has changed their mind, and only the last one counts.
    """
    rows = await db.fetch(
        """select * from (
               select distinct on (o.step_key, o.bank) o.correction_key, o.bank, o.should_be, s.pattern,
                      c.case_id, r.run_id
               from officer_corrections o
               join steps s using (step_key) join cases c using (case_key) join runs r on r.run_key = c.run_key
               where c.case_key <> $1 and s.pattern <> '{}'
                 and o.written_at < (select min(recorded_at) from steps where case_key = $1)
               order by o.step_key, o.bank, o.correction_key desc
           ) latest where should_be is not null order by correction_key desc""",
        case_key,
    )
    return [Lesson(**{**row, "pattern": frozenset(row["pattern"])}) for row in rows]


def find_lesson(lessons: list[Lesson], pattern: list[str], banks: set[str]) -> Lesson | None:
    """The newest lesson about a similar account. `banks` are the case's bank and the account's bank.

    Another bank's officers have no say here. When the lessons disagree, none of them counts.
    """
    similar = [lesson for lesson in lessons if lesson.bank in banks and _alike(lesson.pattern, set(pattern))]
    if len({lesson.should_be for lesson in similar}) != 1:
        return None
    return similar[0]


def _alike(one: frozenset[str], other: set[str]) -> bool:
    def split(pattern):
        types = {name for name in pattern if name.startswith("TYPE_")}
        return types, set(pattern) - types

    (one_type, one_signs), (other_type, other_signs) = split(one), split(other)
    either = one_signs | other_signs
    return one_type == other_type and bool(either) and len(one_signs & other_signs) / len(either) >= ALIKE
