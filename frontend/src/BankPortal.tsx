import { type FormEvent, useState } from "react";
import {
  ApiError,
  type BankDocument,
  type CaseDetail,
  type CaseSummary,
  type CorrectionSummary,
  del,
  type Freeze,
  type LinkedCluster,
  type Notice,
  post,
  put,
  type StepCorrection,
} from "./api";
import { ListNote } from "./ListNote";
import { MoneyMap } from "./MoneyMap";
import { useLoaded } from "./useLoaded";

type Tab = "cases" | "freezes" | "linked" | "corrections" | "notices" | "documents";

function money(amount: number | null): string {
  return amount === null ? "—" : `${amount.toLocaleString()} Tk`;
}

function when(iso: string): string {
  return new Date(iso).toLocaleString();
}

export function BankPortal() {
  const [tab, setTab] = useState<Tab>("cases");
  const [selectedCase, setSelectedCase] = useState<number | null>(null);

  if (selectedCase !== null) {
    return (
      <CaseView
        caseKey={selectedCase}
        onBack={() => setSelectedCase(null)}
        onOpenCase={setSelectedCase}
      />
    );
  }

  return (
    <main>
      <nav className="tabs" aria-label="Portal sections">
        <button className={tab === "cases" ? "main-action" : ""} onClick={() => setTab("cases")}>
          Cases
        </button>
        <button className={tab === "freezes" ? "main-action" : ""} onClick={() => setTab("freezes")}>
          Freezes
        </button>
        <button className={tab === "linked" ? "main-action" : ""} onClick={() => setTab("linked")}>
          Linked cases
        </button>
        <button className={tab === "corrections" ? "main-action" : ""} onClick={() => setTab("corrections")}>
          Corrections
        </button>
        <button className={tab === "notices" ? "main-action" : ""} onClick={() => setTab("notices")}>
          Notices
        </button>
        <button className={tab === "documents" ? "main-action" : ""} onClick={() => setTab("documents")}>
          Documents
        </button>
      </nav>
      {tab === "cases" && <CasesTab onOpen={setSelectedCase} />}
      {tab === "freezes" && <FreezesTab onOpenCase={setSelectedCase} />}
      {tab === "linked" && <LinkedCasesTab onOpenCase={setSelectedCase} />}
      {tab === "corrections" && <CorrectionsTab onOpenCase={setSelectedCase} />}
      {tab === "notices" && <NoticesTab />}
      {tab === "documents" && <DocumentsTab />}
    </main>
  );
}

function CasesTab({ onOpen }: { onOpen: (caseKey: number) => void }) {
  const cases = useLoaded<CaseSummary[]>("/cases");
  return (
    <section className="card">
      <h1>Cases</h1>
      <p>Open, urgent and unsure cases appear first.</p>
      <ListNote list={cases} empty="Your bank has no cases yet." />
      <ul className="rows">
        {cases.data?.map((item) => (
          <li key={item.case_key}>
            <div className="grow">
              <div className="inline-meta">
                <strong>{item.case_id}</strong>
                <small>{item.run_id}</small>
                <span className="tag">{item.kind}</span>
                {item.urgent && <span className="tag URGENT">Urgent</span>}
                {item.unsure && <span className="tag UNSURE">Unsure</span>}
                {item.role === "FREEZE_BANK" && <span className="tag">Cross-bank freeze ({item.bank})</span>}
              </div>
              <p>
                Stolen: {money(item.stolen_amount)} · Active frozen here: {money(item.active_freeze_amount)}
                {item.outcome ? ` · ${item.outcome}` : item.closed_at ? " · Closed" : " · Open"}
              </p>
              {item.unsure && <p className="doubt">Doubt: {item.unsure}</p>}
            </div>
            <time dateTime={item.opened_at}>{when(item.opened_at)}</time>
            <button onClick={() => onOpen(item.case_key)}>Open</button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function FreezesTab({ onOpenCase }: { onOpenCase: (caseKey: number) => void }) {
  const freezes = useLoaded<Freeze[]>("/freezes");
  return (
    <section className="card">
      <h1>Freezes</h1>
      <p>Active and temporary freezes at your bank appear first.</p>
      <ListNote list={freezes} empty="Your bank has no freezes yet." />
      <ul className="rows">
        {freezes.data?.map((freeze) => (
          <li key={`${freeze.run_id}-${freeze.freeze_id}`}>
            <div className="grow">
              <div className="inline-meta">
                <strong>{freeze.freeze_id}</strong>
                <span>{freeze.account_id}</span>
                <strong>{money(freeze.amount)}</strong>
                <span className={`tag ${freeze.kind === "TEMPORARY" ? "UNSURE" : ""}`}>{freeze.kind}</span>
                <span className={`status ${freeze.status === "ACTIVE" ? "APPROVED" : ""}`}>{freeze.status}</span>
              </div>
              <p>
                Case {freeze.case_id} ({freeze.run_id}) · Basis: {freeze.basis}
              </p>
            </div>
            <time dateTime={freeze.since}>{when(freeze.since)}</time>
            <button onClick={() => onOpenCase(freeze.case_key)}>View case</button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function LinkedCasesTab({ onOpenCase }: { onOpenCase: (caseKey: number) => void }) {
  const clusters = useLoaded<LinkedCluster[]>("/linked-cases");
  return (
    <section className="card">
      <h1>Linked cases</h1>
      <p>Victims in the same run whose stolen money reached the same criminal account. Never links through CASH or honest accounts.</p>
      <ListNote list={clusters} empty="No linked cases found yet." />
      <ul className="rows">
        {clusters.data?.map((cluster) => (
          <li key={`${cluster.run_id}-${cluster.account_id}`} className="step-row">
            <div className="grow stack">
              <div className="inline-meta">
                <strong>Shared criminal account: {cluster.account_id}</strong>
                <span className="tag">{cluster.bank}</span>
                <small>{cluster.run_id}</small>
                <span className="tag URGENT">{cluster.cases.length} cases</span>
              </div>
              <ul className="rows">
                {cluster.cases.map((linked) => (
                  <li key={linked.case_key}>
                    <div className="grow">
                      <div className="inline-meta">
                        <strong>{linked.case_id}</strong>
                        <span className="tag">{linked.bank}</span>
                        <span>Stolen: {money(linked.stolen_amount)}</span>
                        {linked.outcome && <span className="status">{linked.outcome}</span>}
                      </div>
                    </div>
                    <time dateTime={linked.opened_at}>{when(linked.opened_at)}</time>
                    {linked.can_open ? (
                      <button onClick={() => onOpenCase(linked.case_key)}>Open</button>
                    ) : (
                      <small>Other bank&apos;s case</small>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function CorrectionsTab({ onOpenCase }: { onOpenCase: (caseKey: number) => void }) {
  const corrections = useLoaded<CorrectionSummary[]>("/corrections");
  return (
    <section className="card">
      <h1>Officer corrections</h1>
      <p>Steps your bank&apos;s officers flagged as wrong, and why.</p>
      <ListNote list={corrections} empty="No officer corrections have been recorded yet." />
      <ul className="rows">
        {corrections.data?.map((item) => (
          <li key={item.correction_key} className="step-row">
            <div className="grow">
              <div className="inline-meta">
                <strong>
                  Case {item.case_id} ({item.run_id})
                </strong>
                <span className="tag">{item.step_kind}</span>
                <span>{item.step_summary}</span>
              </div>
              <p className="correction-text">{item.why}</p>
              <small>Recorded by {item.written_by}</small>
            </div>
            <time dateTime={item.written_at}>{when(item.written_at)}</time>
            <button onClick={() => onOpenCase(item.case_key)}>Open case</button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function NoticesTab() {
  const notices = useLoaded<Notice[]>("/notices");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [replacing, setReplacing] = useState<Notice | null>(null);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string>();

  function startReplace(notice: Notice) {
    setReplacing(notice);
    setTitle(notice.title);
    setBody(notice.body);
    setProblem(undefined);
  }

  function resetForm() {
    setReplacing(null);
    setTitle("");
    setBody("");
    setProblem(undefined);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setProblem(undefined);
    try {
      if (replacing) {
        await put<Notice>(`/notices/${replacing.notice_key}`, { title, body });
      } else {
        await post<Notice>("/notices", { title, body });
      }
      resetForm();
      await notices.reload();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setProblem(error.message);
    } finally {
      setSaving(false);
    }
  }

  async function remove(noticeKey: number) {
    setProblem(undefined);
    try {
      await del(`/notices/${noticeKey}`);
      if (replacing?.notice_key === noticeKey) resetForm();
      await notices.reload();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setProblem(error.message);
    }
  }

  return (
    <>
      <section className="card">
        <h1>{replacing ? `Replace "${replacing.title}"` : "Add a notice"}</h1>
        <p>We use these to answer your customers' questions. They never allow a freeze.</p>
        {problem && (
          <p className="problem" role="alert">
            {problem}
          </p>
        )}
        <form className="stack" onSubmit={save}>
          <label>
            Title
            <input
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              maxLength={200}
              required
              placeholder="e.g. Friday branch hours"
            />
          </label>
          <label>
            Notice text
            <textarea
              rows={3}
              value={body}
              onChange={(event) => setBody(event.target.value)}
              maxLength={4000}
              required
              placeholder="Short factual update for customer questions."
            />
          </label>
          <div className="tabs">
            <button className="main-action" type="submit" disabled={saving}>
              {replacing ? "Save replacement" : "Add notice"}
            </button>
            {replacing && (
              <button type="button" onClick={resetForm} disabled={saving}>
                Cancel
              </button>
            )}
          </div>
        </form>
      </section>

      <section className="card">
        <h2>Current notices</h2>
        <ListNote list={notices} empty="Your bank has no notices now." />
        <ul className="rows">
          {notices.data?.map((notice) => (
            <li key={notice.notice_key} className="step-row">
              <div className="grow">
                <strong>{notice.title}</strong>
                <p>{notice.body}</p>
              </div>
              <time dateTime={notice.written_at}>{when(notice.written_at)}</time>
              <div className="tabs">
                <button type="button" onClick={() => startReplace(notice)}>
                  Replace
                </button>
                <button type="button" onClick={() => remove(notice.notice_key)}>
                  Remove
                </button>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

function DocumentsTab() {
  const docs = useLoaded<BankDocument[]>("/documents");
  return (
    <section className="card">
      <h1>Bank documents</h1>
      <p>Read-only official bank and city rules. Only these documents can authorize a freeze.</p>
      <ListNote list={docs} empty="No bank documents have been loaded yet." />
      <ul className="rows">
        {docs.data?.map((doc) => (
          <li key={`${doc.run_id ?? "lib"}-${doc.document_id}`} className="step-row">
            <div className="grow">
              <div className="inline-meta">
                <strong>{doc.document_id}</strong>
                <span className="tag">{doc.issuer}</span>
                {doc.run_id && <span className="tag UNSURE">Run {doc.run_id}</span>}
                <span>{doc.title}</span>
              </div>
              <p>
                Issued: {doc.issued} · Effective: {doc.effective}
                {doc.replaces ? ` · Replaces: ${doc.replaces}` : ""}
              </p>
              <details className="doc-body">
                <summary>Read document text</summary>
                <pre>{doc.body}</pre>
              </details>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function CaseView({ caseKey, onBack, onOpenCase }: { caseKey: number; onBack: () => void; onOpenCase: (key: number) => void }) {
  const detail = useLoaded<CaseDetail>(`/cases/${caseKey}`);
  const item = detail.data;
  const [flaggingStep, setFlaggingStep] = useState<number | null>(null);
  const [why, setWhy] = useState("");
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string>();

  async function saveCorrection(event: FormEvent, stepKey: number) {
    event.preventDefault();
    setSaving(true);
    setProblem(undefined);
    try {
      await post<StepCorrection>(`/cases/${caseKey}/steps/${stepKey}/corrections`, { why });
      setFlaggingStep(null);
      setWhy("");
      await detail.reload();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setProblem(error.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <main>
      <div>
        <button className="link" onClick={onBack}>
          ← Back to portal
        </button>
      </div>
      {detail.error && (
        <section className="card">
          <p className="problem" role="alert">
            {detail.error.message}
          </p>
        </section>
      )}
      {!item && !detail.error && (
        <section className="card">
          <p>Loading…</p>
        </section>
      )}
      {item && (
        <>
          <section className="card">
            <div className="inline-meta">
              <h1>
                Case {item.case_id} ({item.run_id})
              </h1>
              <span className="tag">{item.kind}</span>
              {item.urgent && <span className="tag URGENT">Urgent</span>}
              {item.unsure && <span className="tag UNSURE">Unsure</span>}
              {item.role === "FREEZE_BANK" && <span className="tag">Cross-bank freeze ({item.bank})</span>}
            </div>
            <p>
              Stolen: {money(item.stolen_amount)} · Outcome: {item.outcome ?? (item.closed_at ? "Closed" : "Open")} ·
              Opened: {when(item.opened_at)}
              {item.closed_at ? ` · Closed: ${when(item.closed_at)}` : ""}
            </p>
            {item.unsure && <p className="doubt">Doubt: {item.unsure}</p>}
            {item.role === "FREEZE_BANK" ? (
              <p>
                Opened at {item.bank}. Only your bank's freezes and the investigation steps are shown.
              </p>
            ) : (
              <>
                {item.customer_id && <p>Customer: {item.customer_id}</p>}
                {item.message_to_caller && (
                  <div>
                    <strong>Message to caller</strong>
                    <p>{item.message_to_caller}</p>
                  </div>
                )}
                {item.report_to_bank && (
                  <div>
                    <strong>Report to bank</strong>
                    <p>{item.report_to_bank}</p>
                  </div>
                )}
              </>
            )}
          </section>

          <section className="card">
            <h2>Freezes at your bank</h2>
            {item.freezes.length === 0 ? (
              <p>No freezes at your bank for this case.</p>
            ) : (
              <ul className="rows">
                {item.freezes.map((freeze) => (
                  <li key={freeze.freeze_id}>
                    <div className="grow">
                      <div className="inline-meta">
                        <strong>{freeze.freeze_id}</strong>
                        <span>{freeze.account_id}</span>
                        <strong>{money(freeze.amount)}</strong>
                        <span className={`tag ${freeze.kind === "TEMPORARY" ? "UNSURE" : ""}`}>{freeze.kind}</span>
                        <span className="status">{freeze.status}</span>
                      </div>
                      <p>Basis: {freeze.basis}</p>
                    </div>
                    <time dateTime={freeze.since}>{when(freeze.since)}</time>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="card">
            <h2>Money map</h2>
            <MoneyMap movements={item.movements} freezes={item.freezes} homeBank={item.bank} />
          </section>

          <section className="card">
            <h2>Linked cases</h2>
            {item.linked_cases.length === 0 ? (
              <p>No other cases in this run share a criminal account with this case.</p>
            ) : (
              <ul className="rows">
                {item.linked_cases.map((linked) => (
                  <li key={linked.case_key}>
                    <div className="grow">
                      <div className="inline-meta">
                        <strong>{linked.case_id}</strong>
                        <span className="tag">{linked.bank}</span>
                        <span>Stolen: {money(linked.stolen_amount)}</span>
                        {linked.outcome && <span className="status">{linked.outcome}</span>}
                      </div>
                      <p>Shared criminal account: {linked.shared_accounts.join(", ")}</p>
                    </div>
                    <time dateTime={linked.opened_at}>{when(linked.opened_at)}</time>
                    {linked.can_open ? (
                      <button onClick={() => onOpenCase(linked.case_key)}>Open</button>
                    ) : (
                      <small>Other bank&apos;s case</small>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="card">
            <h2>Steps</h2>
            {problem && (
              <p className="problem" role="alert">
                {problem}
              </p>
            )}
            {item.steps.length === 0 ? (
              <p>No steps recorded yet.</p>
            ) : (
              <ul className="rows">
                {item.steps.map((step) => (
                  <li key={step.step_key} className="step-row">
                    <div className="grow stack">
                      <div>
                        <div className="inline-meta">
                          <span className="tag">{step.kind}</span>
                          <strong>{step.summary}</strong>
                          {step.result && <span className="status">{step.result}</span>}
                        </div>
                        {step.reason && <p>Reason: {step.reason}</p>}
                        {step.documents.length > 0 && <p>Documents: {step.documents.join(", ")}</p>}
                        {step.evidence.length > 0 && <p>Evidence: {step.evidence.join(" · ")}</p>}
                        {step.unsure && <p className="doubt">Doubt: {step.unsure}</p>}
                      </div>
                      {step.corrections.length > 0 && (
                        <div className="correction-list">
                          {step.corrections.map((correction) => (
                            <div key={correction.correction_key} className="correction-box">
                              <strong>Officer correction</strong>: {correction.why}
                              <div>
                                <small>
                                  {correction.written_by} · {when(correction.written_at)}
                                </small>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                      {flaggingStep === step.step_key ? (
                        <form className="stack" onSubmit={(event) => saveCorrection(event, step.step_key)}>
                          <label>
                            Why was this step wrong?
                            <textarea
                              rows={2}
                              value={why}
                              onChange={(event) => setWhy(event.target.value)}
                              maxLength={2000}
                              required
                              placeholder="Explain what the system missed or judged wrongly."
                            />
                          </label>
                          <div className="tabs">
                            <button className="main-action" type="submit" disabled={saving}>
                              Save correction
                            </button>
                            <button
                              type="button"
                              disabled={saving}
                              onClick={() => {
                                setFlaggingStep(null);
                                setWhy("");
                                setProblem(undefined);
                              }}
                            >
                              Cancel
                            </button>
                          </div>
                        </form>
                      ) : (
                        <div>
                          <button
                            type="button"
                            className="link"
                            onClick={() => {
                              setFlaggingStep(step.step_key);
                              setWhy("");
                              setProblem(undefined);
                            }}
                          >
                            Record officer correction
                          </button>
                        </div>
                      )}
                    </div>
                    <time dateTime={step.at}>{when(step.at)}</time>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </main>
  );
}
