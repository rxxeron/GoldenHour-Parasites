import { useState } from "react";
import type { CaseSummary, Freeze, Me, RunNetwork } from "../api";
import { BankNetwork } from "../BankNetwork";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { LiveBadge } from "../LiveBadge";
import { addUp, MoneyBar, MoneyHeadline } from "../MoneyBar";
import { LIVE, useLoaded } from "../useLoaded";
import { useRun } from "../useRun";
import { clock, count, outcome, percent, plain, taka, useBankNames } from "../words";

type CaseFilter = "all" | "attention" | "open" | "recovered" | "closed";

const isHeld = (freeze: Freeze) => freeze.status === "ACTIVE" || freeze.status === "UNDER_REVIEW";

export function Cases() {
  const cases = useLoaded<CaseSummary[]>("/cases", LIVE);
  const freezes = useLoaded<Freeze[]>("/freezes", LIVE);
  const network = useLoaded<RunNetwork[]>("/network", LIVE);
  const me = useLoaded<Me>("/me");
  const names = useBankNames();
  const [filter, setFilter] = useState<CaseFilter>("all");
  const [query, setQuery] = useState("");

  const { rows, picker, selectedRunId, selectedRunKey } = useRun(cases.data);
  const open = rows.filter((item) => !item.closed_at);
  const closed = rows.filter((item) => Boolean(item.closed_at));
  const needsEyes = (item: CaseSummary) => item.urgent || Boolean(item.unsure);
  const attention = open.filter(needsEyes);
  const recovered = closed.filter((item) => item.outcome === "RECOVERED" || item.outcome === "PARTIAL");

  const totalMoney = addUp(rows.flatMap((item) => item.money ?? []));

  const runFreezes = (freezes.data ?? []).filter(
    (freeze) => selectedRunKey === undefined || freeze.run_key === selectedRunKey,
  );
  const heldFreezes = runFreezes.filter(isHeld);
  const heldAmount = heldFreezes.reduce((sum, freeze) => sum + freeze.amount, 0);
  const tempFreezes = heldFreezes.filter((freeze) => freeze.kind === "TEMPORARY");

  const outcomeCounts = new Map<string, number>();
  for (const item of closed) {
    const code = item.outcome ?? "CLOSED";
    outcomeCounts.set(code, (outcomeCounts.get(code) ?? 0) + 1);
  }

  const normalizedQuery = query.trim().toLowerCase();
  const filteredRows = rows.filter((item) => {
    if (filter === "attention" && !(needsEyes(item) && !item.closed_at)) return false;
    if (filter === "open" && item.closed_at) return false;
    if (filter === "recovered" && !(item.outcome === "RECOVERED" || item.outcome === "PARTIAL")) return false;
    if (filter === "closed" && !item.closed_at) return false;
    if (!normalizedQuery) return true;
    const haystack = [
      item.case_id,
      item.customer_name ?? "",
      names[item.bank] ?? item.bank,
      item.outcome ?? "open",
      item.unsure ?? "",
      caseTitle(item, names),
    ]
      .join(" ")
      .toLowerCase();
    return haystack.includes(normalizedQuery);
  });

  const isFiltered = filter !== "all" || normalizedQuery.length > 0;

  function refreshAll() {
    void Promise.all([cases.reload(), freezes.reload(), network.reload()]);
  }

  return (
    <>
      <div className="toolbar">
        <div className="line">{picker}</div>
        <LiveBadge
          updatedAt={cases.updatedAt}
          error={(cases.error ?? freezes.error ?? network.error)?.message}
          onRefresh={refreshAll}
        />
      </div>

      <ListNote list={cases} empty="Your bank has no cases yet." />

      {rows.length > 0 && (
        <>
          <section className="kpi-grid" aria-label="Bank summary">
            <article className="kpi-card accent-blue">
              <span className="kpi-label">Recovery rate</span>
              <strong className="kpi-value">{percent(totalMoney.frozen, totalMoney.stolen)}</strong>
              <span className="kpi-sub">
                {totalMoney.stolen > 0
                  ? `${taka(totalMoney.frozen)} of ${taka(totalMoney.stolen)} frozen`
                  : "No customer theft reported"}
              </span>
            </article>

            <article className={`kpi-card ${attention.length > 0 ? "accent-urgent" : open.length > 0 ? "accent-gold" : "accent-good"}`}>
              <span className="kpi-label">{selectedRunId ? `Cases in ${selectedRunId}` : "Cases"}</span>
              <strong className="kpi-value">{rows.length}</strong>
              <span className="kpi-sub">
                {open.length} open{attention.length > 0 ? ` (${attention.length} urgent/unsure)` : ""} · {closed.length} finished
              </span>
            </article>

            <article className={`kpi-card ${tempFreezes.length > 0 ? "accent-gold" : ""}`}>
              <span className="kpi-label">Held in your accounts</span>
              <strong className="kpi-value">{taka(heldAmount)}</strong>
              <span className="kpi-sub">
                {count(heldFreezes.length, "active freeze")}
                {tempFreezes.length > 0 ? ` · ${tempFreezes.length} temp` : ""} · <a href="#/freezes">Freezes</a>
              </span>
            </article>

            <article className="kpi-card">
              <span className="kpi-label">Closed outcomes</span>
              {outcomeCounts.size === 0 ? (
                <>
                  <strong className="kpi-value">0</strong>
                  <span className="kpi-sub">No cases closed yet</span>
                </>
              ) : (
                <div className="outcome-pills">
                  {[...outcomeCounts.entries()].map(([code, qty]) => {
                    const [label, tone] = outcome(code);
                    return (
                      <Chip key={code} tone={tone}>
                        {`${qty} ${label}`}
                      </Chip>
                    );
                  })}
                </div>
              )}
            </article>
          </section>

          <section className="card stack">
            <MoneyHeadline money={totalMoney} />
            <p className="soft">Counts your own customers' stolen money across every bank it reached.</p>
          </section>

          <BankNetwork networks={network.data} selectedRunKey={selectedRunKey} ownBank={me.data?.bank} />

          <section className="filter-bar" aria-label="Filter cases">
            <input
              type="search"
              className="search-input"
              placeholder="Search by customer, case ID, or status…"
              aria-label="Search cases"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <div className="filter-pills" role="group" aria-label="Case status filter">
              {(
                [
                  ["all", `All (${rows.length})`],
                  ["attention", `Needs eyes (${attention.length})`],
                  ["open", `Open (${open.length})`],
                  ["recovered", `Recovered (${recovered.length})`],
                  ["closed", `Finished (${closed.length})`],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className="pill"
                  aria-pressed={filter === key}
                  onClick={() => setFilter(key)}
                >
                  {label}
                </button>
              ))}
            </div>
          </section>

          {isFiltered ? (
            filteredRows.length > 0 ? (
              <CaseList title={`Matching cases (${filteredRows.length})`} cases={filteredRows} />
            ) : (
              <section className="card stack tight">
                <p>No cases match your current filter.</p>
                <div>
                  <button
                    type="button"
                    className="compact"
                    onClick={() => {
                      setFilter("all");
                      setQuery("");
                    }}
                  >
                    Clear filters
                  </button>
                </div>
              </section>
            )
          ) : (
            <>
              <CaseList title="Look at these first" cases={attention} />
              <CaseList title="Working on it" cases={open.filter((item) => !needsEyes(item))} />
              <CaseList title="Finished" cases={closed} />
            </>
          )}
        </>
      )}
    </>
  );
}

function CaseList({ title, cases }: { title: string; cases: CaseSummary[] }) {
  if (cases.length === 0) return null;
  return (
    <section className="card stack tight">
      <h2>{title}</h2>
      <ul className="rows">
        {cases.map((item) => (
          <CaseRow key={item.case_key} item={item} />
        ))}
      </ul>
    </section>
  );
}

function CaseRow({ item }: { item: CaseSummary }) {
  const names = useBankNames();
  return (
    <li className="row case clickable-row">
      <div>
        <h3>
          <a href={`#/cases/${item.case_key}`}>{caseTitle(item, names)}</a>
        </h3>
        <p className="soft">
          {item.case_id} ·{" "}
          {item.closed_at ? `${clock(item.opened_at)} to ${clock(item.closed_at)}` : `started ${clock(item.opened_at)}`}
          {item.role === "FREEZE_BANK" ? " · Freeze at your bank" : ""}
        </p>
      </div>
      <div className="stack tight">
        {item.money && <MoneyBar money={item.money} />}
        <strong>{item.unsure ? `Unsure: ${plain(item.unsure, names)}` : moneyInWords(item)}</strong>
      </div>
      <CaseChips item={item} />
    </li>
  );
}

export function CaseChips({ item }: { item: Pick<CaseSummary, "urgent" | "unsure" | "outcome" | "closed_at"> }) {
  const [words, tone] = outcome(item.outcome ?? "CLOSED");
  return (
    <div className="line">
      {item.urgent && !item.closed_at && <Chip tone="urgent">Urgent</Chip>}
      {item.unsure && <Chip tone="unsure">Unsure</Chip>}
      {item.closed_at ? <Chip tone={tone}>{words}</Chip> : <Chip tone="working">Working on it</Chip>}
    </div>
  );
}

function moneyInWords({ money, kind, role, active_freeze_amount }: CaseSummary): string {
  if (role === "FREEZE_BANK") return `${taka(active_freeze_amount)} frozen in your bank`;
  if (!money) return kind === "THEFT" ? "Nothing frozen" : "";
  if (money.frozen === money.stolen) return `All ${taka(money.stolen)} frozen`;
  if (money.frozen > 0) return `${taka(money.frozen)} frozen`;
  return money.for_now > 0 ? `${taka(money.for_now)} frozen for now` : "Nothing frozen yet";
}

type Titled = Pick<CaseSummary, "customer_name" | "bank" | "kind" | "stolen_amount" | "outcome">;

export function isTheft(item: Pick<CaseSummary, "kind" | "outcome">): boolean {
  return item.kind === "THEFT" && item.outcome !== "REJECTED" && item.outcome !== "DUPLICATE";
}

/** A bank that only holds a freeze isn't told who the victim is. */
export function caseTitle(item: Titled, names: Record<string, string>): string {
  const who = item.customer_name ?? `A customer of ${names[item.bank] ?? item.bank}`;
  if (item.kind === "RELEASE") return `${who} wants frozen money back`;
  if (!item.stolen_amount) return `${who} reported a theft`;
  return isTheft(item) ? `${who} lost ${taka(item.stolen_amount)}` : `${who} reported ${taka(item.stolen_amount)} stolen`;
}
