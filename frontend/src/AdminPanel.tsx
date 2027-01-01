import { useState } from "react";
import { ApiError, type Bank, type Officer, post } from "./api";
import { ListNote } from "./ListNote";
import { useLoaded } from "./useLoaded";

const STATUS: Record<Bank["status"], string> = {
  NO_OFFICER: "No officer yet",
  WAITING: "Waiting for approval",
  APPROVED: "Approved",
  SUSPENDED: "Suspended",
};

export function AdminPanel() {
  const banks = useLoaded<Bank[]>("/admin/banks");
  const officers = useLoaded<Officer[]>("/admin/officers");
  const [refusal, setRefusal] = useState<string>();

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
    <main>
      {refusal && (
        <p className="problem" role="alert">
          {refusal}
        </p>
      )}
      <section className="card">
        <h1>Officers</h1>
        <ListNote list={officers} empty="Nobody has signed up yet." />
        <ul className="rows">
          {officers.data?.map((officer) => (
            <li key={officer.user_key}>
              <span className="grow">{officer.email}</span>
              <span>{officer.bank}</span>
              {officer.approved ? (
                <span className="status APPROVED">Approved</span>
              ) : (
                <button
                  className="main-action"
                  aria-label={`Approve ${officer.email}`}
                  onClick={() => act(`/admin/officers/${officer.user_key}/approve`)}
                >
                  Approve
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>
      <section className="card">
        <h1>Banks</h1>
        <p>Suspending a bank closes only its portal. We still handle its cases.</p>
        <ListNote list={banks} empty="There are no banks." />
        <ul className="rows">
          {banks.data?.map(({ bank, name, status }) => (
            <li key={bank}>
              <span className="grow">{name}</span>
              <span className={`status ${status}`}>{STATUS[status]}</span>
              {status === "SUSPENDED" ? (
                <button aria-label={`Restore ${name}`} onClick={() => act(`/admin/banks/${bank}/restore`)}>
                  Restore
                </button>
              ) : (
                <button aria-label={`Suspend ${name}`} onClick={() => act(`/admin/banks/${bank}/suspend`)}>
                  Suspend
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}
