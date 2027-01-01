import { useState } from "react";
import {
  type AdminActivity,
  type AdminCosts,
  type AdminFailures,
  ApiError,
  type Bank,
  type Officer,
  post,
} from "./api";
import { ListNote } from "./ListNote";
import { useLoaded } from "./useLoaded";

type Tab = "access" | "activity" | "failures" | "costs";

const STATUS: Record<Bank["status"], string> = {
  NO_OFFICER: "No officer yet",
  WAITING: "Waiting for approval",
  APPROVED: "Approved",
  SUSPENDED: "Suspended",
};

function usd(amount: number): string {
  return `$${amount.toFixed(4)}`;
}

function money(amount: number): string {
  return `${amount.toLocaleString()} Tk`;
}

function when(iso: string): string {
  return new Date(iso).toLocaleString();
}

export function AdminPanel() {
  const [tab, setTab] = useState<Tab>("access");

  return (
    <main>
      <nav className="tabs" aria-label="Admin sections">
        <button className={tab === "access" ? "main-action" : ""} onClick={() => setTab("access")}>
          Banks &amp; officers
        </button>
        <button className={tab === "activity" ? "main-action" : ""} onClick={() => setTab("activity")}>
          Activity
        </button>
        <button className={tab === "failures" ? "main-action" : ""} onClick={() => setTab("failures")}>
          Failures
        </button>
        <button className={tab === "costs" ? "main-action" : ""} onClick={() => setTab("costs")}>
          LLM costs
        </button>
      </nav>
      {tab === "access" && <AccessTab />}
      {tab === "activity" && <ActivityTab />}
      {tab === "failures" && <FailuresTab />}
      {tab === "costs" && <CostsTab />}
    </main>
  );
}

function AccessTab() {
  const banks = useLoaded<Bank[]>("/admin/banks");
  const officers = useLoaded<Officer[]>("/admin/officers");
  const [refusal, setRefusal] = useState<string>();

  async function act(path: string) {
    setRefusal(undefined);
    try {
      await post(path);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setRefusal(error.message);
    }
    await Promise.all([banks.reload(), officers.reload()]);
  }

  return (
    <>
      {refusal && (
        <p className="problem" role="alert">
          {refusal}
        </p>
      )}
      <section className="card">
        <h1>Officers</h1>
        <ListNote list={officers} empty="Nobody has signed up yet." />
        <ul className="rows">
          {officers.data?.map((officer) => (
            <li key={officer.user_key}>
              <span className="grow">{officer.email}</span>
              <span>{officer.bank}</span>
              {officer.approved ? (
                <span className="status APPROVED">Approved</span>
              ) : (
                <button
                  className="main-action"
                  aria-label={`Approve ${officer.email}`}
                  onClick={() => act(`/admin/officers/${officer.user_key}/approve`)}
                >
                  Approve
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>
      <section className="card">
        <h1>Banks</h1>
        <p>Suspending a bank closes only its portal. We still handle its cases.</p>
        <ListNote list={banks} empty="There are no banks." />
        <ul className="rows">
          {banks.data?.map(({ bank, name, status }) => (
            <li key={bank}>
              <span className="grow">{name}</span>
              <span className={`status ${status}`}>{STATUS[status]}</span>
              {status === "SUSPENDED" ? (
                <button aria-label={`Restore ${name}`} onClick={() => act(`/admin/banks/${bank}/restore`)}>
                  Restore
                </button>
              ) : (
                <button aria-label={`Suspend ${name}`} onClick={() => act(`/admin/banks/${bank}/suspend`)}>
                  Suspend
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

function ActivityTab() {
  const activity = useLoaded<AdminActivity>("/admin/activity");
  const data = activity.data;

  if (activity.error) {
    return (
      <section className="card">
        <p className="problem" role="alert">
          {activity.error.message}
        </p>
      </section>
    );
  }
  if (!data) {
    return (
      <section className="card">
        <p>Loading…</p>
      </section>
    );
  }

  return (
    <>
      <section className="card">
        <h1>Activity across all banks</h1>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Bank</th>
                <th>Open cases</th>
                <th>Urgent</th>
                <th>Closed</th>
                <th>Active freezes</th>
                <th>Frozen amount</th>
                <th>Corrections</th>
              </tr>
            </thead>
            <tbody>
              {data.banks.map((bank) => (
                <tr key={bank.bank}>
                  <td>
                    <strong>{bank.name}</strong> <small>({bank.bank})</small>
                  </td>
                  <td>{bank.open_cases}</td>
                  <td>{bank.urgent_cases > 0 ? <span className="tag URGENT">{bank.urgent_cases}</span> : 0}</td>
                  <td>{bank.closed_cases}</td>
                  <td>{bank.active_freezes}</td>
                  <td>{money(bank.active_frozen_amount)}</td>
                  <td>{bank.corrections}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <h2>Recent steps</h2>
        {data.recent_steps.length === 0 ? (
          <p>No activity recorded yet.</p>
        ) : (
          <ul className="rows">
            {data.recent_steps.map((step) => (
              <li key={step.step_key} className="step-row">
                <div className="grow">
                  <div className="inline-meta">
                    <span className="tag">{step.kind}</span>
                    {step.bank && <span className="tag">{step.bank}</span>}
                    {step.case_id && (
                      <small>
                        {step.case_id} ({step.run_id})
                      </small>
                    )}
                    <strong>{step.summary}</strong>
                    {step.result && <span className="status">{step.result}</span>}
                  </div>
                  {step.unsure && <p className="doubt">Doubt: {step.unsure}</p>}
                </div>
                <time dateTime={step.at}>{when(step.at)}</time>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function FailuresTab() {
  const failures = useLoaded<AdminFailures>("/admin/failures");
  const data = failures.data;

  if (failures.error) {
    return (
      <section className="card">
        <p className="problem" role="alert">
          {failures.error.message}
        </p>
      </section>
    );
  }
  if (!data) {
    return (
      <section className="card">
        <p>Loading…</p>
      </section>
    );
  }

  return (
    <>
      <section className="card">
        <h1>Failed events</h1>
        <p>Events that failed while being processed, including ones that later recovered on retry.</p>
        {data.events.length === 0 ? (
          <p>No event failures recorded.</p>
        ) : (
          <ul className="rows">
            {data.events.map((ev) => (
              <li key={`${ev.run_id}-${ev.n}`} className="step-row">
                <div className="grow">
                  <div className="inline-meta">
                    <strong>
                      {ev.run_id} #{ev.n}
                    </strong>
                    <span className="tag">{ev.kind}</span>
                    <span className={`tag ${ev.handled ? "" : "URGENT"}`}>
                      {ev.handled ? "Recovered" : "Pending retry"}
                    </span>
                    <small>
                      {ev.attempts} {ev.attempts === 1 ? "attempt" : "attempts"}
                    </small>
                  </div>
                  <p className="problem">{ev.error}</p>
                </div>
                <time dateTime={ev.at}>{when(ev.at)}</time>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h2>Failed LLM calls</h2>
        {data.llm_errors.length === 0 ? (
          <p>No LLM call errors recorded.</p>
        ) : (
          <ul className="rows">
            {data.llm_errors.map((call) => (
              <li key={call.call_key} className="step-row">
                <div className="grow">
                  <div className="inline-meta">
                    <span className="tag">{call.task}</span>
                    <strong>{call.model}</strong>
                    {call.bank && <span className="tag">{call.bank}</span>}
                    {call.case_id && (
                      <small>
                        {call.case_id} ({call.run_id})
                      </small>
                    )}
                    <span className="tag URGENT">{call.error}</span>
                  </div>
                  <p>
                    Cost: {usd(call.cost_usd)} · Took {call.took_ms} ms
                  </p>
                </div>
                <time dateTime={call.called_at}>{when(call.called_at)}</time>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function CostsTab() {
  const costs = useLoaded<AdminCosts>("/admin/costs");
  const data = costs.data;

  if (costs.error) {
    return (
      <section className="card">
        <p className="problem" role="alert">
          {costs.error.message}
        </p>
      </section>
    );
  }
  if (!data) {
    return (
      <section className="card">
        <p>Loading…</p>
      </section>
    );
  }

  return (
    <>
      <section className="card">
        <h1>LLM cost summary</h1>
        <div className="stats-grid">
          <div className="stat">
            <small>Total cost</small>
            <strong>{usd(data.total_cost_usd)}</strong>
          </div>
          <div className="stat">
            <small>Total calls</small>
            <strong>{data.total_calls.toLocaleString()}</strong>
          </div>
          <div className="stat">
            <small>Input / cached / output tokens</small>
            <strong>
              {data.total_input_tokens.toLocaleString()} / {data.total_cached_tokens.toLocaleString()} /{" "}
              {data.total_output_tokens.toLocaleString()}
            </strong>
          </div>
          <div className="stat">
            <small>Non-case calls ({data.unassigned_calls})</small>
            <strong>{usd(data.unassigned_cost_usd)}</strong>
          </div>
        </div>
      </section>

      <section className="card">
        <h2>By model</h2>
        {data.by_model.length === 0 ? (
          <p>No LLM calls recorded yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Calls</th>
                  <th>Errors</th>
                  <th>Input</th>
                  <th>Cached</th>
                  <th>Output</th>
                  <th>Cost</th>
                </tr>
              </thead>
              <tbody>
                {data.by_model.map((row) => (
                  <tr key={row.model}>
                    <td>
                      <strong>{row.model}</strong>
                    </td>
                    <td>{row.calls}</td>
                    <td>{row.failed_calls}</td>
                    <td>{row.input_tokens.toLocaleString()}</td>
                    <td>{row.cached_tokens.toLocaleString()}</td>
                    <td>{row.output_tokens.toLocaleString()}</td>
                    <td>
                      <strong>{usd(row.cost_usd)}</strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card">
        <h2>Cost per case</h2>
        {data.by_case.length === 0 ? (
          <p>No case-linked LLM calls recorded yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Case</th>
                  <th>Bank</th>
                  <th>Kind</th>
                  <th>Outcome</th>
                  <th>Calls</th>
                  <th>Tokens (in / out)</th>
                  <th>Cost</th>
                </tr>
              </thead>
              <tbody>
                {data.by_case.map((row) => (
                  <tr key={row.case_key}>
                    <td>
                      <strong>{row.case_id}</strong> <small>({row.run_id})</small>
                    </td>
                    <td>{row.bank}</td>
                    <td>{row.kind}</td>
                    <td>{row.outcome ?? "Open"}</td>
                    <td>{row.calls}</td>
                    <td>
                      {row.input_tokens.toLocaleString()} / {row.output_tokens.toLocaleString()}
                    </td>
                    <td>
                      <strong>{usd(row.cost_usd)}</strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
