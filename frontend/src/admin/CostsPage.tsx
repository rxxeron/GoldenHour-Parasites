import type { Costs } from "../api";
import { LIVE, useLoaded } from "../useLoaded";
import { count, dollars, sentence, useBankNames } from "../words";

export function CostsPage() {
  const { data: costs, error } = useLoaded<Costs>("/admin/costs", LIVE);
  const names = useBankNames();
  if (!costs) return error ? <p className="problem">{error.message}</p> : <p>Loading…</p>;

  const inCases = costs.cases.reduce((sum, item) => sum + item.usd, 0);
  const most = Math.max(...costs.tasks.map((task) => task.usd), 0.000001);
  return (
    <>
      <header className="stack tight">
        <h1 className="number">
          {dollars(costs.total_usd)} in total
          {costs.case_count > 0 && `, ${dollars(inCases / costs.case_count)} for each case`}
        </h1>
        <p className="soft">
          An estimate from the models' list prices, for {count(costs.case_count, "case")}. The total also covers
          questions and documents that belong to no case.
        </p>
      </header>
      <section className="stack tight">
        <h2>What we paid for</h2>
        <ul className="rows">
          {costs.tasks.map((task) => (
            <li key={task.task} className="row cost">
              <div>
                <h3>{sentence(task.task)}</h3>
                <p className="soft">{count(task.calls, "call")}</p>
              </div>
              <div className="cost-bar" style={{ width: `${(100 * task.usd) / most}%` }} />
              <h3>{dollars(task.usd)}</h3>
            </li>
          ))}
        </ul>
      </section>
      <section className="stack tight">
        <h2>Case by case, highest first</h2>
        <ul className="rows">
          {costs.cases.map((item) => (
            <li key={item.case_key} className="row case-cost">
              <h3>{item.case_id}</h3>
              <span>Run {item.run_id}</span>
              <span>{names[item.bank] ?? item.bank}</span>
              <span>{count(item.calls, "call")}</span>
              <h3>{dollars(item.usd)}</h3>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
