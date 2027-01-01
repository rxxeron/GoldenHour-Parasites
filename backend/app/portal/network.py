"""Multi-bank API connectivity (BANK_JOINED) and cross-bank freeze/transfer corridors per run."""

from dataclasses import dataclass
from datetime import datetime

import asyncpg


@dataclass(frozen=True)
class BankConnection:
    bank: str
    name: str
    connected: bool
    joining: bool
    connected_at: datetime | None


@dataclass(frozen=True)
class CrossBankLink:
    from_bank: str
    to_bank: str
    cases: int
    freezes: int
    frozen_amount: int
    moved_amount: int


@dataclass(frozen=True)
class RunNetwork:
    run_key: int
    run_id: str
    status: str
    banks: list[BankConnection]
    links: list[CrossBankLink]


async def network_by_run(db: asyncpg.Pool, *, only_bank: str | None = None) -> list[RunNetwork]:
    """Per-run bank API connectivity and cross-bank collaboration corridors.

    When `only_bank` is set (bank portal), only corridors involving that bank are returned so no
    institution sees activity solely between two other banks.
    """
    runs = await db.fetch(
        """select r.run_key, r.run_id, r.status
           from runs r
           where exists (select 1 from cases c where c.run_key = r.run_key)
              or exists (select 1 from events e where e.run_key = r.run_key and e.kind = 'BANK_JOINED')
           order by r.run_key desc
           limit 20"""
    )
    if not runs:
        return []

    run_keys = [row["run_key"] for row in runs]
    all_banks = await db.fetch("select bank, name from portal_banks order by name")

    joined_rows = await db.fetch(
        """select run_key,
                  payload->>'bank' as bank,
                  bool_or(handled_at is not null) as connected,
                  min(at) as connected_at
           from events
           where run_key = any($1::bigint[]) and kind = 'BANK_JOINED' and payload ? 'bank'
           group by run_key, payload->>'bank'""",
        run_keys,
    )
    joined_map = {(row["run_key"], row["bank"]): row for row in joined_rows}

    # Cross-bank freezes (victim bank -> freeze bank)
    freeze_rows = await db.fetch(
        """select c.run_key, c.bank as from_bank, f.bank as to_bank,
                  count(distinct c.case_key)::int as cases,
                  count(f.freeze_id)::int as freezes,
                  coalesce(sum(f.amount) filter (where f.status in ('ACTIVE', 'UNDER_REVIEW')), 0)::bigint
                      as frozen_amount
           from freezes f
           join cases c on c.case_key = f.case_key
           where c.run_key = any($1::bigint[]) and f.bank <> c.bank
           group by c.run_key, c.bank, f.bank""",
        run_keys,
    )

    # Cross-bank stolen money movements (victim bank -> destination bank, excluding CASH)
    move_rows = await db.fetch(
        """select c.run_key, c.bank as from_bank, m.to_bank as to_bank,
                  count(distinct c.case_key)::int as cases,
                  coalesce(sum(m.amount), 0)::bigint as moved_amount
           from movements m
           join cases c on c.case_key = m.case_key
           where c.run_key = any($1::bigint[]) and m.to_account <> 'CASH' and m.to_bank <> c.bank
           group by c.run_key, c.bank, m.to_bank""",
        run_keys,
    )

    links_by_run: dict[int, dict[tuple[str, str], dict[str, int]]] = {}
    for row in freeze_rows:
        pair = (row["from_bank"], row["to_bank"])
        if only_bank and only_bank not in pair:
            continue
        bucket = links_by_run.setdefault(row["run_key"], {}).setdefault(
            pair, {"cases": 0, "freezes": 0, "frozen_amount": 0, "moved_amount": 0}
        )
        bucket["cases"] = max(bucket["cases"], row["cases"])
        bucket["freezes"] = row["freezes"]
        bucket["frozen_amount"] = row["frozen_amount"]

    for row in move_rows:
        pair = (row["from_bank"], row["to_bank"])
        if only_bank and only_bank not in pair:
            continue
        bucket = links_by_run.setdefault(row["run_key"], {}).setdefault(
            pair, {"cases": 0, "freezes": 0, "frozen_amount": 0, "moved_amount": 0}
        )
        bucket["cases"] = max(bucket["cases"], row["cases"])
        bucket["moved_amount"] = row["moved_amount"]

    result: list[RunNetwork] = []
    for run in runs:
        rk = run["run_key"]
        bank_states = []
        for bank in all_banks:
            joined = joined_map.get((rk, bank["bank"]))
            bank_states.append(
                BankConnection(
                    bank=bank["bank"],
                    name=bank["name"],
                    connected=bool(joined and joined["connected"]),
                    joining=bool(joined and not joined["connected"]),
                    connected_at=joined["connected_at"] if joined else None,
                )
            )
        corridors = [
            CrossBankLink(from_bank=pair[0], to_bank=pair[1], **stats)
            for pair, stats in sorted(
                links_by_run.get(rk, {}).items(),
                key=lambda item: (item[1]["frozen_amount"], item[1]["moved_amount"]),
                reverse=True,
            )
        ]
        result.append(
            RunNetwork(
                run_key=rk,
                run_id=run["run_id"],
                status=run["status"],
                banks=bank_states,
                links=corridors,
            )
        )
    return result
