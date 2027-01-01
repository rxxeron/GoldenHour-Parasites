import type { LinkedCase, LinkedCluster } from "../api";
import { ListNote } from "../ListNote";
import { LiveBadge } from "../LiveBadge";
import { LIVE, useLoaded } from "../useLoaded";
import { useRun } from "../useRun";
import { capital, count, taka, useBankNames } from "../words";

export function LinkedCases() {
  const clusters = useLoaded<LinkedCluster[]>("/linked-cases", LIVE);
  const { rows, picker } = useRun(clusters.data);
  return (
    <>
      <div className="toolbar">
        <header className="stack tight">
          <div className="line">
            <h1>Linked cases</h1>
            {picker}
          </div>
          <p className="soft">
            Victims whose stolen money reached the same criminal account. Cash and honest accounts never link anyone.
          </p>
        </header>
        <LiveBadge
          updatedAt={clusters.updatedAt}
          error={clusters.error?.message}
          onRefresh={() => void clusters.reload()}
        />
      </div>
      <ListNote list={clusters} empty="No cases are linked yet." />
      {rows.map((cluster, index) => (
        <section key={`${cluster.run_key}-${cluster.account_id}-${index}`} className="card stack tight">
          <h2>
            {capital(cluster.account_id)} got money from {count(cluster.cases.length, "victim")}
          </h2>
          <p className="soft">In run {cluster.run_id}</p>
          <ul className="rows">
            {cluster.cases.map((item) => (
              <li key={item.case_key}>
                <LinkedCaseLine item={item} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

export function LinkedCaseLine({ item }: { item: LinkedCase }) {
  const names = useBankNames();
  const amount = item.stolen_amount ? `, ${taka(item.stolen_amount)} stolen` : "";
  const words = `${item.case_id} at ${names[item.bank] ?? item.bank}${amount}`;
  return item.can_open ? <a href={`#/cases/${item.case_key}`}>{words}</a> : <p>{words}</p>;
}
