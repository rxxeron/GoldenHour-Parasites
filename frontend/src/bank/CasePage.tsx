import { useState } from "react";
import type { BankDocument, CaseDetail } from "../api";
import {
  asCaseStep,
  CasePipelineRibbon,
  FlowTimeline,
  ResponsibilityStrip,
  SupportingDocsPanel,
} from "../DecisionFlow";
import { DocumentModal, findDocument } from "../DocumentModal";
import { EvidenceContext, EvidenceModal } from "../Evidence";
import { LiveBadge } from "../LiveBadge";
import { MoneyBar } from "../MoneyBar";
import { MoneyMap } from "../MoneyMap";
import { LIVE, useLoaded } from "../useLoaded";
import { clock, count, dollars, plain, taka, useBankNames } from "../words";
import { CaseChips, caseTitle, isTheft } from "./Cases";
import { LinkedCaseLine } from "./LinkedCases";
import { StepBody } from "./StepRow";

export function CasePage({ caseKey }: { caseKey: string }) {
  const { data: item, error, updatedAt, reload } = useLoaded<CaseDetail>(`/cases/${caseKey}`, LIVE);
  const docs = useLoaded<BankDocument[]>("/documents");
  const [openDocId, setOpenDocId] = useState<string | null>(null);
  const [openEvidenceId, setOpenEvidenceId] = useState<string | null>(null);
  const names = useBankNames();
  const source = { caseKey: Number(caseKey), isAdmin: false, isHome: item?.role === "HOME", open: setOpenEvidenceId };

  return (
    <EvidenceContext value={source}>
      <header className="stack tight">
        <div className="toolbar">
          <a href="#/cases">← All cases</a>
          <LiveBadge updatedAt={updatedAt} error={error?.message} onRefresh={() => void reload()} />
        </div>
        {error && (
          <p className="problem" role="alert">
            {error.message}
          </p>
        )}
        {!item && !error && <p>Loading…</p>}
        {item && (
          <>
            <div className="line">
              <h1 className="grow">{caseTitle(item, names)}</h1>
              <CaseChips item={item} />
            </div>
            <p className="soft">
              Case {item.case_id} · Run {item.run_id} · Started {clock(item.opened_at)}
              {item.closed_at && `, finished ${clock(item.closed_at)}`}
            </p>
          </>
        )}
      </header>
      {item && (
        <>
          {item.money && (
            <section className="card">
              <MoneyBar money={item.money} large />
            </section>
          )}
          {item.role === "FREEZE_BANK" && (
            <p className="panel blue">
              This customer belongs to {names[item.bank] ?? item.bank}. You see it because we froze money in your bank.
            </p>
          )}
          {item.trail.flows.length > 0 && (
            <section className="card stack">
              <h2>{isTheft(item) ? "Where the money went" : "The payment we checked"}</h2>
              <MoneyMap trail={item.trail} stolen={item.stolen_amount ?? 1} isTheft={isTheft(item)} />
              <small>At other banks you see the bank and the amounts. Only its own bank sees an account's number.</small>
            </section>
          )}
          <div className="columns">
            <section className="card stack">
              <div className="stack tight">
                <h2>Decision &amp; AI flow</h2>
                <ResponsibilityStrip />
              </div>
              <CasePipelineRibbon steps={item.steps} aiCalls={item.ai_calls} />
              <SupportingDocsPanel
                steps={item.steps}
                aiCalls={item.ai_calls}
                files={item.files}
                freezeBases={item.freezes.map((f) => f.basis)}
                documents={docs.data ?? []}
                runKey={item.run_key}
                onOpenDoc={setOpenDocId}
              />
              <FlowTimeline
                steps={item.steps}
                aiCalls={item.ai_calls}
                documents={docs.data ?? []}
                runKey={item.run_key}
                mergeAiIntoSteps={true}
                defaultNewestFirst={false}
                onOpenDoc={setOpenDocId}
                renderStepBody={(step) => (
                  <StepBody
                    step={asCaseStep(step)}
                    caseKey={item.case_key}
                    onCorrected={reload}
                    documents={docs.data ?? []}
                    runKey={item.run_key}
                    onOpenDoc={setOpenDocId}
                  />
                )}
              />
            </section>
            <Side item={item} documents={docs.data ?? []} onOpenDoc={setOpenDocId} />
          </div>
          <DocumentModal
            documentId={openDocId}
            runKey={item.run_key}
            documents={docs.data ?? []}
            onClose={() => setOpenDocId(null)}
          />
          {openEvidenceId && <EvidenceModal evidenceId={openEvidenceId} onClose={() => setOpenEvidenceId(null)} />}
        </>
      )}
    </EvidenceContext>
  );
}

function Side({
  item,
  documents,
  onOpenDoc,
}: {
  item: CaseDetail;
  documents: BankDocument[];
  onOpenDoc: (documentId: string) => void;
}) {
  const names = useBankNames();
  const doubts = [...new Set([item.unsure, ...item.steps.map((step) => step.unsure)])].filter((doubt) => doubt !== null);
  return (
    <aside className="stack">
      {doubts.length > 0 && (
        <section className="panel gold">
          <h3>What we're unsure about</h3>
          {doubts.map((doubt) => (
            <p key={doubt}>{plain(doubt, names)}</p>
          ))}
        </section>
      )}
      {item.customer_wrote && (
        <section className="panel">
          <h3>What {item.customer_name} wrote</h3>
          <p>{item.customer_wrote}</p>
        </section>
      )}
      {item.message_to_caller && (
        <section className="panel">
          <h3>What we told them</h3>
          <p>{item.message_to_caller}</p>
        </section>
      )}
      {item.report_to_bank && (
        <section className="panel">
          <h3>Report to your bank</h3>
          <p>{plain(item.report_to_bank, names)}</p>
        </section>
      )}
      {item.linked_cases.length > 0 && (
        <section className="panel">
          <h3>Linked cases</h3>
          <p>Their stolen money reached the same account.</p>
          {item.linked_cases.map((other) => (
            <LinkedCaseLine key={other.case_key} item={other} />
          ))}
        </section>
      )}
      {item.freezes.length > 0 && (
        <section className="panel">
          <h3>Frozen in your accounts</h3>
          {item.freezes.map((freeze) => (
            <p key={freeze.freeze_id}>
              <strong>{taka(freeze.amount)}</strong> in {freeze.account_id}, allowed by{" "}
              {findDocument(documents, freeze.basis, item.run_key) ? (
                <button type="button" className="rule-chip-btn" onClick={() => onOpenDoc(freeze.basis)}>
                  {freeze.basis}
                </button>
              ) : (
                <span className="reference">{freeze.basis}</span>
              )}
            </p>
          ))}
        </section>
      )}
      <section className="panel">
        <h3>LLM cost</h3>
        <strong className="big">{dollars(item.llm_cost_usd)}</strong>
        <p className="soft">{count(item.llm_calls, "call")} for this case</p>
      </section>
    </aside>
  );
}
