import type { Freeze } from "../api";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { LiveBadge } from "../LiveBadge";
import { LIVE, useLoaded } from "../useLoaded";
import { clock, sentence, taka, type Tone } from "../words";

const isHeld = (freeze: Freeze) => freeze.status === "ACTIVE" || freeze.status === "UNDER_REVIEW";
const sum = (freezes: Freeze[]) => freezes.reduce((total, freeze) => total + freeze.amount, 0);

export function Freezes() {
  const freezes = useLoaded<Freeze[]>("/freezes", LIVE);
  const held = freezes.data?.filter(isHeld) ?? [];
  const ended = freezes.data?.filter((freeze) => !isHeld(freeze)) ?? [];
  const forNow = held.filter((freeze) => freeze.kind === "TEMPORARY");
  return (
    <>
      <div className="toolbar">
        {held.length > 0 ? <h1 className="number">{taka(sum(held))} is frozen in your accounts</h1> : <h1>Freezes</h1>}
        <LiveBadge updatedAt={freezes.updatedAt} onRefresh={() => void freezes.reload()} />
      </div>
      {forNow.length > 0 && (
        <section className="panel red">
          <h2>{taka(sum(forNow))} is frozen only for now</h2>
          <p>A temporary freeze ends by itself. We renew it while we wait for the missing proof.</p>
        </section>
      )}
      <ListNote list={freezes} empty="Nothing is frozen at your bank." />
      <FreezeList title="Frozen now" freezes={held} />
      <FreezeList title="Ended" freezes={ended} />
    </>
  );
}

function FreezeList({ title, freezes }: { title: string; freezes: Freeze[] }) {
  if (freezes.length === 0) return null;
  return (
    <section className="card stack tight">
      <h2>{title}</h2>
      <ul className="rows">
        {freezes.map((freeze) => (
          <li key={`${freeze.case_key}-${freeze.freeze_id}`} className="row freeze">
            <div>
              <h3>{freeze.account_id}</h3>
              <p className="soft">
                Since {clock(freeze.since)}, in run {freeze.run_id}
              </p>
            </div>
            <h3>{taka(freeze.amount)}</h3>
            <span title="The bank document that allows it">{freeze.basis}</span>
            <a href={`#/cases/${freeze.case_key}`}>{freeze.case_id}</a>
            <FreezeChip freeze={freeze} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function FreezeChip({ freeze }: { freeze: Freeze }) {
  const [words, tone]: [string, Tone] =
    freeze.status !== "ACTIVE"
      ? [sentence(freeze.status), freeze.status === "UNDER_REVIEW" ? "unsure" : "plain"]
      : freeze.kind === "TEMPORARY"
        ? ["Frozen for now", "working"]
        : ["Frozen", "frozen"];
  return <Chip tone={tone}>{words}</Chip>;
}
