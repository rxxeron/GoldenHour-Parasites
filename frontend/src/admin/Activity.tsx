import type { AdminActivity, AdminFailures, BankMoney, Refusal } from "../api";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { addUp, MoneyBar, MoneyHeadline } from "../MoneyBar";
import { LIVE, useLoaded } from "../useLoaded";
import { useRun } from "../useRun";
import { capital, clock, count, plain, sentence, taka, type Tone, useBankNames } from "../words";

export function Activity() {
  const money = useLoaded<BankMoney[]>("/admin/money", LIVE);
  const { rows, picker } = useRun(money.data);
  const most = Math.max(...rows.map((bank) => bank.stolen), 1);

  return (
    <>
      {picker}
      <ListNote list={money} empty="No run has started yet." />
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
      <LatestSteps />
      <Failures />
    </>
  );
}

function LatestSteps() {
  const activity = useLoaded<AdminActivity>("/admin/activity", LIVE);
  const names = useBankNames();
  const latest = activity.data?.recent_steps.slice(0, 8);
  if (!latest?.length) return null;
  return (
    <section className="stack tight">
      <h2>Latest steps</h2>
      <ul className="rows">
        {latest.map((step) => (
          <li key={step.step_key} className="step">
            <time dateTime={step.at}>{clock(step.at)}</time>
            <div>
              <h3>{plain(step.summary, names)}</h3>
              <p className="soft">
                {step.case_id ? `Case ${step.case_id}` : "A message without a case"}
                {step.bank && ` at ${names[step.bank] ?? step.bank}`}, in run {step.run_id}
              </p>
            </div>
          </li>
        ))}
      </ul>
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

function Failures() {
  const failures = useLoaded<AdminFailures>("/admin/failures", LIVE);
  const refusals = useLoaded<Refusal[]>("/admin/refusals", LIVE);
  const names = useBankNames();
  const error = failures.error ?? refusals.error;
  const isLoaded = failures.data && refusals.data;
  const troubles = [
    ...(failures.data?.events.map(fromEvent) ?? []),
    ...(failures.data?.llm_errors.map(fromModel) ?? []),
    ...(refusals.data?.map(fromBank) ?? []),
  ].sort((a, b) => b.at.localeCompare(a.at));

  return (
    <section className="stack tight">
      <h2>What failed</h2>
      {error && <p className="problem">{error.message}</p>}
      {isLoaded && troubles.length === 0 && <p>Nothing has failed.</p>}
      <ul className="rows">
        {troubles.map((trouble, index) => (
          <li key={index} className="step">
            <time dateTime={trouble.at}>{clock(trouble.at)}</time>
            <div className="line">
              <div className="grow">
                <h3>{plain(trouble.title, names)}</h3>
                <p>
                  {capital(plain(trouble.detail, names))}
                  {trouble.run && ` (run ${trouble.run})`}
                </p>
              </div>
              <Chip tone={trouble.status[1]}>{trouble.status[0]}</Chip>
            </div>
          </li>
        ))}
      </ul>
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
