"""Money map hops and linked cases derived from movements, freezes and account verdicts.

Linked cases connect victims in the same run whose stolen money reached the same criminal account.
Never link through CASH or an account judged HONEST.
"""

from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class Movement:
    ref: str
    at: datetime
    amount: int
    from_account: str
    to_account: str
    to_bank: str
    verdict: str | None  # CRIMINAL, UNSURE, HONEST or None (e.g. CASH or unassessed)


@dataclass(frozen=True)
class LinkedCase:
    case_key: int
    case_id: str
    run_id: str
    bank: str
    stolen_amount: int | None
    outcome: str | None
    opened_at: datetime
    shared_accounts: list[str]
    can_open: bool


@dataclass(frozen=True)
class LinkedCluster:
    run_key: int
    run_id: str
    account_id: str
    bank: str
    cases: list[LinkedCase]


async def case_movements(db: asyncpg.Pool, case_key: int, bank: str, case_bank: str) -> list[Movement]:
    """Transfer hops for a case, with each destination account's latest verdict.

    For a FREEZE_BANK (not the home bank), only hops touching its bank are shown and the
    originating victim account is masked so another bank's victim ID is never leaked.
    """
    rows = await db.fetch(
        """with verdicts as (
               select distinct on (acc) acc, split_part(result, ' ', 1) as verdict
               from steps, lateral unnest(evidence) as acc
               where case_key = $1 and kind = 'ASSESS' and result is not null
               order by acc, step_key desc
           )
           select m.ref, m.at, m.amount, m.from_account, m.to_account, m.to_bank,
                  case when m.to_account = 'CASH' then null else v.verdict end as verdict
           from movements m
           left join verdicts v on v.acc = m.to_account
           where m.case_key = $1
           order by m.at, m.ref""",
        case_key,
    )
    if case_bank == bank:
        return [Movement(**row) for row in rows]

    destinations = {row["to_account"] for row in rows}
    bank_accounts = {row["to_account"] for row in rows if row["to_bank"] == bank and row["to_account"] != "CASH"}
    visible: list[Movement] = []
    for row in rows:
        if row["to_bank"] != bank and row["from_account"] not in bank_accounts:
            continue
        source = row["from_account"]
        if source not in destinations and source not in bank_accounts:
            source = f"Victim ({case_bank})"
        visible.append(
            Movement(
                ref=row["ref"],
                at=row["at"],
                amount=row["amount"],
                from_account=source,
                to_account=row["to_account"],
                to_bank=row["to_bank"],
                verdict=row["verdict"],
            )
        )
    return visible


# Common CTE computing per-(case_key, account) criminal/honest flags within a run.
_LINK_CANDIDATES_CTE = """
with verdicts as (
    select distinct on (case_key, acc)
           case_key, acc, split_part(result, ' ', 1) as verdict
    from steps, lateral unnest(evidence) as acc
    where case_key is not null and kind = 'ASSESS' and result is not null
    order by case_key, acc, step_key desc
),
account_hits as (
    select distinct c.run_key, m.case_key, m.to_account as account_id, m.to_bank as bank,
           (v.verdict = 'CRIMINAL' or exists (
               select 1 from freezes f where f.case_key = m.case_key and f.account_id = m.to_account
           )) as is_criminal,
           coalesce(v.verdict = 'HONEST', false) as is_honest
    from movements m
    join cases c on c.case_key = m.case_key
    left join verdicts v on v.case_key = m.case_key and v.acc = m.to_account
    where m.to_account <> 'CASH'
)
"""


async def linked_cases_for(db: asyncpg.Pool, case_key: int, bank: str) -> list[LinkedCase]:
    """Other cases in the same run whose stolen money reached a shared criminal account."""
    rows = await db.fetch(
        _LINK_CANDIDATES_CTE
        + """
        select c2.case_key, c2.case_id, r.run_id, c2.bank, c2.stolen_amount, c2.outcome, c2.opened_at,
               array_agg(distinct a1.account_id order by a1.account_id) as shared_accounts,
               (c2.bank = $2 or exists (
                   select 1 from freezes f where f.case_key = c2.case_key and f.bank = $2
               )) as can_open
        from account_hits a1
        join account_hits a2
          on a2.run_key = a1.run_key
         and a2.account_id = a1.account_id
         and a2.case_key <> a1.case_key
        join cases c2 on c2.case_key = a2.case_key
        join runs r on r.run_key = c2.run_key
        where a1.case_key = $1
          and not a1.is_honest
          and not a2.is_honest
          and (a1.is_criminal or a2.is_criminal)
        group by c2.case_key, r.run_id
        order by c2.opened_at desc, c2.case_key desc
        """,
        case_key,
        bank,
    )
    return [
        LinkedCase(**{**row, "outcome": row["outcome"] if row["can_open"] else None})
        for row in rows
    ]


async def list_linked_clusters(db: asyncpg.Pool, bank: str) -> list[LinkedCluster]:
    """Shared criminal accounts linking 2+ cases where at least one case involves this bank."""
    rows = await db.fetch(
        _LINK_CANDIDATES_CTE
        + """
        , linked_accounts as (
            select run_key, account_id, min(bank) as bank
            from account_hits
            where not is_honest
            group by run_key, account_id
            having count(distinct case_key) >= 2 and bool_or(is_criminal)
        ),
        visible_accounts as (
            select la.run_key, la.account_id, la.bank
            from linked_accounts la
            where la.bank = $1
               or exists (
                   select 1 from account_hits ah
                   join cases c on c.case_key = ah.case_key
                   where ah.run_key = la.run_key and ah.account_id = la.account_id and not ah.is_honest
                     and (c.bank = $1 or exists (
                         select 1 from freezes f where f.case_key = c.case_key and f.bank = $1
                     ))
               )
        )
        select va.run_key, r.run_id, va.account_id, va.bank as account_bank,
               c.case_key, c.case_id, c.bank, c.stolen_amount, c.outcome, c.opened_at,
               (c.bank = $1 or exists (
                   select 1 from freezes f where f.case_key = c.case_key and f.bank = $1
               )) as can_open
        from visible_accounts va
        join runs r on r.run_key = va.run_key
        join account_hits ah
          on ah.run_key = va.run_key and ah.account_id = va.account_id and not ah.is_honest
        join cases c on c.case_key = ah.case_key
        order by va.run_key desc, va.account_id, c.opened_at desc, c.case_key desc
        """,
        bank,
    )
    clusters: dict[tuple[int, str], LinkedCluster] = {}
    for row in rows:
        key = (row["run_key"], row["account_id"])
        if key not in clusters:
            clusters[key] = LinkedCluster(
                run_key=row["run_key"],
                run_id=row["run_id"],
                account_id=row["account_id"],
                bank=row["account_bank"],
                cases=[],
            )
        clusters[key].cases.append(
            LinkedCase(
                case_key=row["case_key"],
                case_id=row["case_id"],
                run_id=row["run_id"],
                bank=row["bank"],
                stolen_amount=row["stolen_amount"],
                outcome=row["outcome"] if row["can_open"] else None,
                opened_at=row["opened_at"],
                shared_accounts=[row["account_id"]],
                can_open=row["can_open"],
            )
        )
    return list(clusters.values())
