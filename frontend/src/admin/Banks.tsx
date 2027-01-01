import { useState } from "react";
import { ApiError, type Bank, type Officer, post } from "../api";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { LiveBadge } from "../LiveBadge";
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
  const approvedBanks = banks.data?.filter((bank) => bank.status === "APPROVED").length ?? 0;
  const suspendedBanks = banks.data?.filter((bank) => bank.status === "SUSPENDED").length ?? 0;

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

  function refreshAll() {
    void Promise.all([banks.reload(), officers.reload()]);
  }

  return (
    <>
      <div className="toolbar">
        <header className="stack tight">
          <h1>
            {waiting.length > 0
              ? `${count(waiting.length, "officer")} waiting for approval`
              : "Banks & officers"}
          </h1>
          <p className="soft">Approve only people you know. We do not check emails.</p>
        </header>
        <LiveBadge updatedAt={banks.updatedAt ?? officers.updatedAt} onRefresh={refreshAll} />
      </div>

      {refusal && (
        <p className="problem" role="alert">
          {refusal}
        </p>
      )}

      {banks.data && (
        <section className="kpi-grid" aria-label="Bank and officer overview">
          <article className={`kpi-card ${waiting.length > 0 ? "accent-gold" : "accent-good"}`}>
            <span className="kpi-label">Pending approvals</span>
            <strong className="kpi-value">{waiting.length}</strong>
            <span className="kpi-sub">
              {waiting.length > 0 ? "Waiting for admin review" : "No officers waiting"}
            </span>
          </article>
          <article className="kpi-card accent-blue">
            <span className="kpi-label">Approved officers</span>
            <strong className="kpi-value">{approved.length}</strong>
            <span className="kpi-sub">Active bank portal logins</span>
          </article>
          <article className="kpi-card accent-good">
            <span className="kpi-label">Active banks</span>
            <strong className="kpi-value">
              {approvedBanks} / {banks.data.length}
            </strong>
            <span className="kpi-sub">Banks with an approved officer</span>
          </article>
          <article className={`kpi-card ${suspendedBanks > 0 ? "accent-urgent" : ""}`}>
            <span className="kpi-label">Suspended portals</span>
            <strong className="kpi-value">{suspendedBanks}</strong>
            <span className="kpi-sub">Cases still run while suspended</span>
          </article>
        </section>
      )}

      {waiting.length > 0 && (
        <OfficerList
          title="Waiting for approval"
          officers={waiting}
          onDecide={(officer, decision) => act(`/admin/officers/${officer.user_key}/${decision}`)}
        />
      )}

      <section className="card stack tight">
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
                  className={isSuspended ? "compact" : "danger compact"}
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
  onDecide?: (officer: Officer, decision: "approve" | "decline") => void;
}

function OfficerList({ title, officers, onDecide }: OfficerListProps) {
  const names = useBankNames();
  return (
    <section className="card stack tight">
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
            {onDecide ? (
              <div className="line">
                <button
                  className="danger compact"
                  aria-label={`Decline ${officer.email}`}
                  onClick={() => onDecide(officer, "decline")}
                >
                  Decline
                </button>
                <button
                  className="primary compact"
                  aria-label={`Approve ${officer.email}`}
                  onClick={() => onDecide(officer, "approve")}
                >
                  Approve
                </button>
              </div>
            ) : (
              <Chip tone="good">Approved</Chip>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
