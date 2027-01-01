import type { AdminCosts } from "../api";
import { LIVE, useLoaded } from "../useLoaded";
import { count, dollars, useBankNames } from "../words";

export function CostsPage() {
  const { data: costs, error } = useLoaded<AdminCosts>("/admin/costs", LIVE);
  const names = useBankNames();
  if (!costs) return error ? <p className="problem">{error.message}</p> : <p>Loading…</p>;

  const cases = costs.by_case.length;
  const perCase = (costs.total_cost_usd - costs.unassigned_cost_usd) / cases;
  const most = Math.max(...costs.by_model.map((model) => model.cost_usd), 0.000001);
  return (
    <>
      <header className="stack tight">
        <h1 className="number">
          {dollars(costs.total_cost_usd)} in total
          {cases > 0 && `, ${dollars(perCase)} for each case`}
        </h1>
        <p className="soft">
          An estimate from the models' list prices, for {count(cases, "case")}. The total also covers
          questions and documents that belong to no case.
        </p>
      </header>
      <section className="stack tight">
        <h2>Model by model</h2>
        <ul className="rows">
          {costs.by_model.map((model) => (
            <li key={model.model} className="row cost">
              <div>
                <h3>{model.model}</h3>
                <p className="soft">{count(model.calls, "call")}</p>
              </div>
              <div className="cost-bar" style={{ width: `${(100 * model.cost_usd) / most}%` }} />
              <h3>{dollars(model.cost_usd)}</h3>
            </li>
          ))}
        </ul>
      </section>
      <section className="stack tight">
        <h2>Case by case, highest first</h2>
        <ul className="rows">
          {costs.by_case.map((item) => (
            <li key={item.case_key} className="row case-cost">
              <h3>{item.case_id}</h3>
              <span>Run {item.run_id}</span>
              <span>{names[item.bank] ?? item.bank}</span>
              <span>{count(item.calls, "call")}</span>
              <h3>{dollars(item.cost_usd)}</h3>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
