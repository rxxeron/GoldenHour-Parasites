import type { BankActivity, Failure } from "../api";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { addUp, MoneyBar, MoneyHeadline } from "../MoneyBar";
import { LIVE, useLoaded } from "../useLoaded";
import { useRun } from "../useRun";
import { capital, clock, count, plain, sentence, taka, useBankNames } from "../words";

export function Activity() {
  const activity = useLoaded<BankActivity[]>("/admin/activity", LIVE);
  const { rows, picker } = useRun(activity.data);
  const most = Math.max(...rows.map((bank) => bank.stolen), 1);

  return (
    <>
      {picker}
      <ListNote list={activity} empty="No run has started yet." />
      {rows.length > 0 && (
        <>
          <section className="stack">
            <MoneyHeadline money={addUp(rows)} />
          </section>
          <section className="stack tight">
            <h2>Bank by bank</h2>
            <ul className="rows">
              {rows.map((bank) => (
                <li key={bank.bank} className="row activity">
                  <h3>{bank.name}</h3>
                  <span>
                    {count(bank.cases, "case")}
                    {bank.open_cases > 0 && `, ${bank.open_cases} open`}
                  </span>
                  <div style={{ width: `${(100 * bank.stolen) / most}%` }}>
                    {bank.stolen > 0 && <MoneyBar money={bank} />}
                  </div>
                  <strong>
                    {bank.stolen > 0 ? `${bank.frozen.toLocaleString("en-US")} of ${taka(bank.stolen)}` : "Nothing stolen"}
                  </strong>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
      <Failures />
    </>
  );
}

function Failures() {
  const failures = useLoaded<Failure[]>("/admin/failures", LIVE);
  const names = useBankNames();
  return (
    <section className="stack tight">
      <h2>What failed</h2>
      <ListNote list={failures} empty="Nothing has failed." />
      <ul className="rows">
        {failures.data?.map((failure, index) => (
          <li key={index} className="step">
            <time dateTime={failure.at}>{clock(failure.at)}</time>
            <div className="line">
              <div className="grow">
                <h3>{title(failure, names)}</h3>
                <p>
                  {capital(plain(failure.detail.replace(/^REJECTED:?\s*/, ""), names))}
                  {failure.run_id && ` (run ${failure.run_id})`}
                </p>
              </div>
              <Chip tone={failure.solved ? "good" : "urgent"}>{failure.solved ? "Solved" : "Not solved"}</Chip>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function title(failure: Failure, names: Record<string, string>): string {
  if (failure.kind === "REFUSED") return `A bank refused: ${plain(failure.what, names)}`;
  if (failure.kind === "EVENT") return `We had trouble with ${failure.what}`;
  const [task = "", model = "A model"] = failure.what.split(" with ");
  return `${model} gave no usable answer: ${sentence(task).toLowerCase()}`;
}
