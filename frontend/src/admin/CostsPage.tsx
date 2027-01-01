import type { AdminCosts } from "../api";
import { LiveBadge } from "../LiveBadge";
import { LIVE, useLoaded } from "../useLoaded";
import { count, dollars, useBankNames } from "../words";

export function CostsPage() {
  const { data: costs, error, updatedAt, reload } = useLoaded<AdminCosts>("/admin/costs", LIVE);
  const names = useBankNames();
  if (!costs) return error ? <p className="problem">{error.message}</p> : <p>Loading…</p>;

  const cases = costs.by_case.length;
  const perCase = cases > 0 ? (costs.total_cost_usd - costs.unassigned_cost_usd) / cases : 0;
  const most = Math.max(...costs.by_model.map((model) => model.cost_usd), 0.000001);

  return (
    <>
      <div className="toolbar">
        <header className="stack tight">
          <h1 className="number">
            {dollars(costs.total_cost_usd)} in total
            {cases > 0 && `, ${dollars(perCase)} per case`}
          </h1>
          <p className="soft">
            Estimated from model list prices across {count(cases, "case")}. Includes questions and document parsing.
          </p>
        </header>
        <LiveBadge updatedAt={updatedAt} onRefresh={() => void reload()} />
      </div>

      <section className="kpi-grid" aria-label="Cost summary">
        <article className="kpi-card accent-blue">
          <span className="kpi-label">Total AI spend</span>
          <strong className="kpi-value">{dollars(costs.total_cost_usd)}</strong>
          <span className="kpi-sub">{count(costs.total_calls, "total call")}</span>
        </article>
        <article className="kpi-card accent-good">
          <span className="kpi-label">Average per case</span>
          <strong className="kpi-value">{cases > 0 ? dollars(perCase) : "—"}</strong>
          <span className="kpi-sub">Across {count(cases, "case")}</span>
        </article>
        <article className="kpi-card">
          <span className="kpi-label">Shared / non-case</span>
          <strong className="kpi-value">{dollars(costs.unassigned_cost_usd)}</strong>
          <span className="kpi-sub">Rule parsing & general questions</span>
        </article>
        <article className="kpi-card">
          <span className="kpi-label">Models used</span>
          <strong className="kpi-value">{costs.by_model.length}</strong>
          <span className="kpi-sub">Code makes every final decision</span>
        </article>
      </section>

      <section className="card stack tight">
        <h2>Model by model</h2>
        <ul className="rows">
          {costs.by_model.map((model) => (
            <li key={model.model} className="row cost">
              <div>
                <h3>{model.model}</h3>
                <p className="soft">{count(model.calls, "call")}</p>
              </div>
              <div className="bar-track">
                <div className="cost-bar" style={{ width: `${(100 * model.cost_usd) / most}%` }} />
              </div>
              <h3>{dollars(model.cost_usd)}</h3>
            </li>
          ))}
        </ul>
      </section>

      <section className="card stack tight">
        <h2>Case by case, highest first</h2>
        <ul className="rows">
          {costs.by_case.map((item) => (
            <li key={item.case_key} className="row case-cost">
              <h3>{item.case_id}</h3>
              <span className="soft">Run {item.run_id}</span>
              <span>{names[item.bank] ?? item.bank}</span>
              <span className="soft">{count(item.calls, "call")}</span>
              <h3>{dollars(item.cost_usd)}</h3>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
