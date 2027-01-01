import type { CaseSummary } from "../api";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { addUp, MoneyBar, MoneyHeadline } from "../MoneyBar";
import { LIVE, useLoaded } from "../useLoaded";
import { useRun } from "../useRun";
import { clock, outcome, plain, taka, useBankNames } from "../words";

export function Cases() {
  const cases = useLoaded<CaseSummary[]>("/cases", LIVE);
  const { rows, picker } = useRun(cases.data);
  const open = rows.filter((item) => !item.closed_at);
  const needsEyes = (item: CaseSummary) => item.urgent || Boolean(item.unsure);

  return (
    <>
      {picker}
      <ListNote list={cases} empty="Your bank has no cases yet." />
      {rows.length > 0 && (
        <section className="stack">
          <MoneyHeadline money={addUp(rows.flatMap((item) => item.money ?? []))} />
          <p className="soft">This counts your own customers' stolen money, at every bank it reached.</p>
        </section>
      )}
      <CaseList title="Look at these first" cases={open.filter(needsEyes)} />
      <CaseList title="Working on it" cases={open.filter((item) => !needsEyes(item))} />
      <CaseList title="Finished" cases={rows.filter((item) => item.closed_at)} />
    </>
  );
}

function CaseList({ title, cases }: { title: string; cases: CaseSummary[] }) {
  if (cases.length === 0) return null;
  return (
    <section className="stack tight">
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
    <li className="row case">
      <div>
        <h3>
          <a href={`#/cases/${item.case_key}`}>{caseTitle(item, names)}</a>
        </h3>
        <p className="soft">
          {item.case_id}, {item.closed_at ? `${clock(item.opened_at)} to ${clock(item.closed_at)}` : `started ${clock(item.opened_at)}`}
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
