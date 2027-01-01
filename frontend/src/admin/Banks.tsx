import { useState } from "react";
import { ApiError, type Bank, type Officer, post } from "../api";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { LIVE, useLoaded } from "../useLoaded";
import { clock, count, day, type Tone, useBankNames } from "../words";

const STATUS: Record<Bank["status"], [string, Tone]> = {
  NO_OFFICER: ["No officer yet", "plain"],
  WAITING: ["Waiting for approval", "unsure"],
  APPROVED: ["Approved", "good"],
  SUSPENDED: ["Suspended", "urgent"],
};

export function Banks() {
  const banks = useLoaded<Bank[]>("/admin/banks", LIVE);
  const officers = useLoaded<Officer[]>("/admin/officers", LIVE);
  const [refusal, setRefusal] = useState<string>();
  const waiting = officers.data?.filter((officer) => !officer.approved) ?? [];
  const approved = officers.data?.filter((officer) => officer.approved) ?? [];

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
      <header className="stack tight">
        <h1>
          {waiting.length > 0
            ? `${count(waiting.length, "officer")} ${waiting.length === 1 ? "is" : "are"} waiting for you`
            : "Nobody is waiting for approval"}
        </h1>
        <p className="soft">Approve only people you know. We do not check emails.</p>
        {refusal && (
          <p className="problem" role="alert">
            {refusal}
          </p>
        )}
      </header>
      {waiting.length > 0 && (
        <OfficerList
          title="Waiting for approval"
          officers={waiting}
          onApprove={(officer) => act(`/admin/officers/${officer.user_key}/approve`)}
        />
      )}
      <section className="stack tight">
        <h2>Banks</h2>
        <p className="soft">Suspending a bank closes only its portal. We still handle its cases.</p>
        <ListNote list={banks} empty="There are no banks." />
        <ul className="rows">
          {banks.data?.map(({ bank, name, status }) => {
            const [words, tone] = STATUS[status];
            const isSuspended = status === "SUSPENDED";
            return (
              <li key={bank} className="row bank">
                <h3>{name}</h3>
                <div>
                  <Chip tone={tone}>{words}</Chip>
                </div>
                <button
                  className={isSuspended ? "" : "danger"}
                  aria-label={`${isSuspended ? "Restore" : "Suspend"} ${name}`}
                  onClick={() => act(`/admin/banks/${bank}/${isSuspended ? "restore" : "suspend"}`)}
                >
                  {isSuspended ? "Restore" : "Suspend"}
                </button>
              </li>
            );
          })}
        </ul>
      </section>
      <ListNote list={officers} empty="No officer has signed up yet." />
      {approved.length > 0 && <OfficerList title="Approved officers" officers={approved} />}
    </>
  );
}

interface OfficerListProps {
  title: string;
  officers: Officer[];
  onApprove?: (officer: Officer) => void;
}

function OfficerList({ title, officers, onApprove }: OfficerListProps) {
  const names = useBankNames();
  return (
    <section className="stack tight">
      <h2>{title}</h2>
      <ul className="rows">
        {officers.map((officer) => (
          <li key={officer.user_key} className="row officer">
            <div>
              <h3>{officer.email}</h3>
              <p className="soft">
                Signed up {day(officer.signed_up_at)} at {clock(officer.signed_up_at)}
              </p>
            </div>
            <strong>{names[officer.bank] ?? officer.bank}</strong>
            {onApprove ? (
              <button className="primary" aria-label={`Approve ${officer.email}`} onClick={() => onApprove(officer)}>
                Approve
              </button>
            ) : (
              <Chip tone="good">Approved</Chip>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
