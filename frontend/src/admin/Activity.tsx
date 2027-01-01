import { useState } from "react";
import type { AdminActivity, AdminCosts, AdminFailures, BankMoney, Officer, Refusal } from "../api";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { LiveBadge } from "../LiveBadge";
import { addUp, MoneyBar, MoneyHeadline } from "../MoneyBar";
import { LIVE, useLoaded } from "../useLoaded";
import { useRun } from "../useRun";
import { capital, clock, count, dollars, percent, plain, sentence, taka, type Tone, useBankNames } from "../words";

export function Activity() {
  const money = useLoaded<BankMoney[]>("/admin/money", LIVE);
  const activity = useLoaded<AdminActivity>("/admin/activity", LIVE);
  const failures = useLoaded<AdminFailures>("/admin/failures", LIVE);
  const refusals = useLoaded<Refusal[]>("/admin/refusals", LIVE);
  const costs = useLoaded<AdminCosts>("/admin/costs", LIVE);
  const officers = useLoaded<Officer[]>("/admin/officers", LIVE);
  const [scopeAllRuns, setScopeAllRuns] = useState(false);

  const { rows, picker, selectedRunId } = useRun(money.data);
  const most = Math.max(...rows.map((bank) => bank.stolen), 1);
  const totalMoney = addUp(rows);
  const totalCases = rows.reduce((sum, bank) => sum + bank.cases, 0);
  const openCases = rows.reduce((sum, bank) => sum + bank.open_cases, 0);
  const closedCases = Math.max(0, totalCases - openCases);
  const pendingOfficers = officers.data?.filter((officer) => !officer.approved).length ?? 0;

  const allTroubles = [
    ...(failures.data?.events.map(fromEvent) ?? []),
    ...(failures.data?.llm_errors.map(fromModel) ?? []),
    ...(refusals.data?.map(fromBank) ?? []),
  ].sort((a, b) => b.at.localeCompare(a.at));

  const scopedTroubles =
    scopeAllRuns || !selectedRunId
      ? allTroubles
      : allTroubles.filter((trouble) => !trouble.run || trouble.run === selectedRunId);
  const unresolvedCount = scopedTroubles.filter((trouble) => trouble.status[1] === "urgent").length;

  function refreshAll() {
    void Promise.all([
      money.reload(),
      activity.reload(),
      failures.reload(),
      refusals.reload(),
      costs.reload(),
      officers.reload(),
    ]);
  }

  const perCaseCost =
    costs.data && costs.data.by_case.length > 0
      ? (costs.data.total_cost_usd - costs.data.unassigned_cost_usd) / costs.data.by_case.length
      : null;

  return (
    <>
      <div className="toolbar">
        <div className="line">
          {picker}
          {selectedRunId && (
            <div className="segmented" role="group" aria-label="Feed scope">
              <button
                type="button"
                className="pill"
                aria-pressed={!scopeAllRuns}
                onClick={() => setScopeAllRuns(false)}
              >
                {`Run ${selectedRunId}`}
              </button>
              <button
                type="button"
                className="pill"
                aria-pressed={scopeAllRuns}
                onClick={() => setScopeAllRuns(true)}
              >
                All runs
              </button>
            </div>
          )}
        </div>
        <LiveBadge updatedAt={money.updatedAt ?? activity.updatedAt} onRefresh={refreshAll} />
      </div>

      <ListNote list={money} empty="No run has started yet." />

      {rows.length > 0 && (
        <>
          <section className="kpi-grid" aria-label="Key metrics">
            <article className="kpi-card accent-blue">
              <span className="kpi-label">Recovery rate</span>
              <strong className="kpi-value">{percent(totalMoney.frozen, totalMoney.stolen)}</strong>
              <span className="kpi-sub">
                {totalMoney.stolen > 0
                  ? `${taka(totalMoney.frozen)} of ${taka(totalMoney.stolen)} frozen`
                  : "No stolen money reported"}
                {totalMoney.for_now > 0 ? ` · ${taka(totalMoney.for_now)} temp` : ""}
              </span>
            </article>

            <article className={`kpi-card ${openCases > 0 ? "accent-gold" : "accent-good"}`}>
              <span className="kpi-label">{selectedRunId ? `Cases in ${selectedRunId}` : "Cases"}</span>
              <strong className="kpi-value">{totalCases}</strong>
              <span className="kpi-sub">
                {closedCases} closed · {openCases > 0 ? <strong>{openCases} open</strong> : "0 open"}
              </span>
            </article>

            <article className={`kpi-card ${unresolvedCount > 0 ? "accent-urgent" : "accent-good"}`}>
              <span className="kpi-label">System health</span>
              <strong className="kpi-value">
                {unresolvedCount === 0 ? "All clear" : count(unresolvedCount, "issue")}
              </strong>
              <span className="kpi-sub">
                {pendingOfficers > 0 ? (
                  <a href="#/banks">{`${count(pendingOfficers, "officer")} waiting for approval`}</a>
                ) : scopedTroubles.length === 0 ? (
                  "0 failures or refusals"
                ) : (
                  `${count(scopedTroubles.length, "resolved notice")}`
                )}
              </span>
            </article>

            <article className="kpi-card">
              <span className="kpi-label">AI spend</span>
              <strong className="kpi-value">{costs.data ? dollars(costs.data.total_cost_usd) : "—"}</strong>
              <span className="kpi-sub">
                {costs.data ? (
                  <>
                    {perCaseCost !== null ? `${dollars(perCaseCost)}/case · ` : ""}
                    {`${count(costs.data.total_calls, "call")} · `}
                    <a href="#/costs">Details</a>
                  </>
                ) : (
                  "Loading cost summary…"
                )}
              </span>
            </article>
          </section>

          <section className="card stack">
            <MoneyHeadline money={totalMoney} />
          </section>

          <section className="card stack tight">
            <div className="line">
              <h2 className="grow">Bank by bank</h2>
              <small>{count(rows.filter((bank) => bank.cases > 0).length, "active bank")}</small>
            </div>
            <ul className="rows">
              {rows.map((bank) => (
                <li key={bank.bank} className="row activity">
                  <div>
                    <h3>{bank.name}</h3>
                    <small>
                      {count(bank.cases, "case")}
                      {bank.open_cases > 0 && ` · ${bank.open_cases} open`}
                    </small>
                  </div>
                  <div className="bar-track">
                    <div style={{ width: `${(100 * bank.stolen) / most}%` }}>
                      {bank.stolen > 0 && <MoneyBar money={bank} />}
                    </div>
                  </div>
                  <div className="bank-amount">
                    <strong>
                      {bank.stolen > 0
                        ? `${bank.frozen.toLocaleString("en-US")} of ${taka(bank.stolen)}`
                        : "Nothing stolen"}
                    </strong>
                    {bank.stolen > 0 && (
                      <Chip tone={bank.frozen >= bank.stolen ? "good" : bank.frozen > 0 ? "working" : "plain"}>
                        {percent(bank.frozen, bank.stolen)}
                      </Chip>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}

      <div className="activity-lower">
        <LatestSteps
          steps={activity.data?.recent_steps}
          selectedRunId={scopeAllRuns ? undefined : selectedRunId}
          error={activity.error?.message}
        />
        <Failures
          troubles={scopedTroubles}
          isLoaded={Boolean(failures.data && refusals.data)}
          error={(failures.error ?? refusals.error)?.message}
          scopeLabel={scopeAllRuns || !selectedRunId ? "any run" : `run ${selectedRunId}`}
        />
      </div>
    </>
  );
}

function LatestSteps({
  steps,
  selectedRunId,
  error,
}: {
  steps?: AdminActivity["recent_steps"];
  selectedRunId?: string;
  error?: string;
}) {
  const names = useBankNames();
  const filtered = (steps ?? [])
    .filter((step) => !selectedRunId || step.run_id === selectedRunId)
    .slice(0, 10);

  return (
    <section className="card stack tight">
      <div className="line">
        <h2 className="grow">Latest steps</h2>
        <small>{selectedRunId ? `Run ${selectedRunId}` : "All runs"}</small>
      </div>
      {error && <p className="problem">{error}</p>}
      {!error && steps && filtered.length === 0 && (
        <p className="soft">No recent steps recorded for {selectedRunId ? `run ${selectedRunId}` : "any run"}.</p>
      )}
      {filtered.length > 0 && (
        <ul className="rows">
          {filtered.map((step) => (
            <li key={step.step_key} className="step">
              <time dateTime={step.at}>{clock(step.at)}</time>
              <div>
                <h3>{plain(step.summary, names)}</h3>
                <p className="soft">
                  {step.case_id ? `Case ${step.case_id}` : "Message without a case"}
                  {step.bank && ` · ${names[step.bank] ?? step.bank}`} · {step.run_id}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

interface Trouble {
  at: string;
  title: string;
  detail: string;
  run: string | null;
  status: [string, Tone];
}

function Failures({
  troubles,
  isLoaded,
  error,
  scopeLabel,
}: {
  troubles: Trouble[];
  isLoaded: boolean;
  error?: string;
  scopeLabel: string;
}) {
  const names = useBankNames();

  return (
    <section className="card stack tight">
      <div className="line">
        <h2 className="grow">What failed</h2>
        <small>{troubles.length === 0 ? "Healthy" : count(troubles.length, "item")}</small>
      </div>
      {error && <p className="problem">{error}</p>}
      {isLoaded && troubles.length === 0 && (
        <div className="empty-good">
          <strong>All clear</strong>
          <p className="soft">No event errors, model failures, or bank refusals in {scopeLabel}.</p>
        </div>
      )}
      {troubles.length > 0 && (
        <ul className="rows">
          {troubles.map((trouble, index) => (
            <li key={index} className="step">
              <time dateTime={trouble.at}>{clock(trouble.at)}</time>
              <div className="line">
                <div className="grow">
                  <h3>{plain(trouble.title, names)}</h3>
                  <p className="soft">
                    {capital(plain(trouble.detail, names))}
                    {trouble.run && ` (run ${trouble.run})`}
                  </p>
                </div>
                <Chip tone={trouble.status[1]}>{trouble.status[0]}</Chip>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function fromEvent(event: AdminFailures["events"][number]): Trouble {
  return {
    at: event.at,
    title: `We had trouble with event ${event.n}`,
    detail: `${event.error}. Tried ${count(event.attempts, "time")}`,
    run: event.run_id,
    status: event.handled ? ["Solved", "good"] : ["Trying again", "urgent"],
  };
}

function fromModel(call: AdminFailures["llm_errors"][number]): Trouble {
  return {
    at: call.called_at,
    title: `${call.model} gave no usable answer`,
    detail: `${sentence(call.task)}: ${call.error}`,
    run: call.run_id,
    status: ["Answer not used", "plain"],
  };
}

function fromBank(refusal: Refusal): Trouble {
  return {
    at: refusal.at,
    title: `A bank refused: ${refusal.summary}`,
    detail: refusal.result.replace(/^REJECTED:?\s*/, ""),
    run: refusal.run_id,
    status: refusal.solved ? ["Solved", "good"] : ["Refused", "urgent"],
  };
}
