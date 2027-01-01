import { type ReactNode, useState } from "react";
import type { ActivityAiCall, AdminCaseBrief, AiCall, BankDocument, CaseFile, Step } from "./api";
import { Chip } from "./Chip";
import { findDocument } from "./DocumentModal";
import { capital, clock, count, dollars, outcome, plain, taka, type Tone, useBankNames } from "./words";

export type Actor = "ai" | "code" | "bank" | "customer" | "system";

export interface ActorMeta {
  actor: Actor;
  who: string;
  role: string;
}

export const AI_TASKS: Record<string, { label: string; role: string }> = {
  READ_MESSAGE: { label: "Parsed caller message into facts", role: "Fact extraction" },
  READ_FILE: { label: "Read receipt or police report", role: "Document OCR" },
  CHECK_FILE: { label: "Cross-checked numbers in scan", role: "Cross-check" },
  COPY_DOCUMENT: { label: "Transcribed scanned bank document", role: "Rule digitization" },
  READ_RULE: { label: "Interpreted bank rule change", role: "Rule analysis" },
  CHOOSE_DOCUMENTS: { label: "Selected relevant bank rules", role: "Retrieval" },
  ANSWER_QUESTION: { label: "Drafted customer question answer", role: "Drafting" },
  CHECK_STORY: { label: "Verified caller explanation", role: "Story check" },
  CHECK_NOTE: { label: "Compared caller story against payment note", role: "Payment note check" },
  SECOND_OPINION: { label: "Estimated theft likelihood", role: "Advisory only" },
};

export function actorOfStep(kind: string, bankName?: string | null, attachedAi?: FlowAiLike[]): ActorMeta {
  switch (kind) {
    case "ADVICE": {
      const model = attachedAi?.find((c) => c.task === "SECOND_OPINION")?.model;
      return {
        actor: "ai",
        who: model ? `AI Advisor · ${model}` : "AI Advisor",
        role: "Advisory only",
      };
    }
    case "ASSESS":
      return { actor: "code", who: "Rule Engine (Code)", role: "Account check" };
    case "DECISION":
      return { actor: "code", who: "Rule Engine (Code)", role: "Final decision" };
    case "CLOSE":
      return { actor: "code", who: "Rule Engine (Code)", role: "Case closed" };
    case "FREEZE":
    case "RELEASE":
      return {
        actor: "bank",
        who: bankName ? `Bank API · ${bankName}` : "Bank API",
        role: kind === "FREEZE" ? "Freeze executed" : "Release executed",
      };
    case "MESSAGE":
    case "ANSWER":
    case "FILE":
    case "NOTE":
      return {
        actor: "customer",
        who: "Customer",
        role: kind === "MESSAGE" ? "Initial report" : kind === "ANSWER" ? "Follow-up reply" : "Supporting proof",
      };
    default:
      return { actor: "system", who: "Golden Hour System", role: "Reply" };
  }
}

export function describeAiCall(task: string, model: string): { meta: ActorMeta; title: string } {
  const info = AI_TASKS[task] ?? { label: task.replaceAll("_", " ").toLowerCase(), role: "AI task" };
  return {
    meta: {
      actor: "ai",
      who: `AI · ${model}`,
      role: info.role,
    },
    title: info.label,
  };
}

export function labelEvidence(ref: string): string {
  if (/^TX-/i.test(ref)) return `Transfer ${ref}`;
  if (/^MSG-/i.test(ref)) return `Message ${ref}`;
  if (/^ST-/i.test(ref)) return `Caller statement ${ref}`;
  if (/^FZ-/i.test(ref)) return `Freeze ${ref}`;
  if (/^(BC|DW|NB|OH|SK)-\d+$/i.test(ref)) return `Account ${ref}`;
  return ref;
}

export interface FlowStepLike {
  step_key: number;
  at: string;
  recorded_at?: string;
  kind: string;
  summary: string;
  result: string | null;
  reason?: string | null;
  documents?: string[];
  evidence?: string[];
  unsure?: string | null;
  case_id?: string | null;
  run_id?: string;
  bank?: string | null;
}

export type FlowAiLike = (AiCall | ActivityAiCall) & {
  case_id?: string | null;
  run_id?: string | null;
  bank?: string | null;
};

type TimelineEntry =
  | { id: string; sortAt: number; seq: number; displayAt: string; actor: Actor; kind: "step"; step: FlowStepLike; ai: FlowAiLike[] }
  | { id: string; sortAt: number; seq: number; displayAt: string; actor: "ai"; kind: "ai"; call: FlowAiLike };

const VERDICTS: [start: string, words: string, tone: Tone][] = [
  ["CRIMINAL", "Looks criminal", "urgent"],
  ["HONEST", "Looks honest", "good"],
  ["UNSURE", "Unsure", "unsure"],
  ["ACCEPTED", "Accepted", "good"],
  ["REJECTED", "Refused", "urgent"],
];

/** Pick the candidate step whose recorded timestamp is closest to the AI call, preventing multi-caller piling on step 0. */
function pickClosestStep(candidates: FlowStepLike[], callAtMs: number): FlowStepLike | undefined {
  if (candidates.length === 0) return undefined;
  if (candidates.length === 1) return candidates[0];
  let best = candidates[0];
  let bestDiff = Math.abs((Date.parse(best!.recorded_at ?? best!.at) || 0) - callAtMs);
  for (let i = 1; i < candidates.length; i++) {
    const candidate = candidates[i]!;
    const diff = Math.abs((Date.parse(candidate.recorded_at ?? candidate.at) || 0) - callAtMs);
    if (diff < bestDiff) {
      best = candidate;
      bestDiff = diff;
    }
  }
  return best;
}

/** Attach AI calls to the case step they powered so there are no duplicate cards or clock jumps. */
function mergeStepsAndAi(steps: FlowStepLike[], aiCalls: FlowAiLike[], mergeIntoSteps: boolean): TimelineEntry[] {
  const orderedSteps = [...steps].sort((a, b) => a.step_key - b.step_key);
  const attached = new Map<number, FlowAiLike[]>();
  const standaloneAi: FlowAiLike[] = [];

  if (mergeIntoSteps && orderedSteps.length > 0) {
    const byKind = (kind: string) => orderedSteps.filter((s) => s.kind === kind);
    const attach = (candidates: FlowStepLike[], call: FlowAiLike) => {
      const target = pickClosestStep(candidates, Date.parse(call.at) || 0);
      if (!target) {
        standaloneAi.push(call);
        return;
      }
      const list = attached.get(target.step_key) ?? [];
      list.push(call);
      attached.set(target.step_key, list);
    };

    for (const call of [...aiCalls].sort((a, b) => a.call_key - b.call_key)) {
      if (call.task === "SECOND_OPINION") {
        attach(byKind("ADVICE"), call);
      } else if (call.task === "READ_MESSAGE") {
        attach(byKind("MESSAGE"), call);
      } else if (call.task === "READ_FILE" || call.task === "CHECK_FILE") {
        const files = byKind("FILE");
        attach(files.length > 0 ? files : byKind("MESSAGE"), call);
      } else if (call.task === "CHECK_NOTE") {
        const notes = byKind("NOTE");
        const assess = byKind("ASSESS");
        attach(notes.length > 0 ? notes : assess.length > 0 ? assess : byKind("ANSWER"), call);
      } else if (call.task === "CHECK_STORY") {
        const answers = byKind("ANSWER");
        attach(answers.length > 0 ? answers : byKind("DECISION"), call);
      } else {
        standaloneAi.push(call);
      }
    }
  } else {
    standaloneAi.push(...aiCalls);
  }

  return [
    ...orderedSteps.map((step): TimelineEntry => {
      const ai = attached.get(step.step_key) ?? [];
      const meta = actorOfStep(step.kind, step.bank, ai);
      return {
        id: `step-${step.step_key}`,
        sortAt: Date.parse(step.recorded_at ?? step.at) || 0,
        seq: step.step_key,
        displayAt: step.at,
        actor: meta.actor,
        kind: "step",
        step,
        ai,
      };
    }),
    ...standaloneAi.map((call): TimelineEntry => ({
      id: `ai-${call.call_key}`,
      sortAt: Date.parse(call.at) || 0,
      seq: call.call_key,
      displayAt: call.at,
      actor: "ai",
      kind: "ai",
      call,
    })),
  ];
}

export function ResponsibilityStrip() {
  return (
    <div className="responsibility-strip" aria-label="Who makes decisions">
      <span className="actor-badge ai">AI Models</span>
      <span className="soft">read messages &amp; advise</span>
      <span className="flow-arrow" aria-hidden="true">→</span>
      <span className="actor-badge code">Rule Engine (Code)</span>
      <span className="soft">decides under bank rules</span>
      <span className="flow-arrow" aria-hidden="true">→</span>
      <span className="actor-badge bank">Bank API</span>
      <span className="soft">executes freeze / release</span>
    </div>
  );
}

export function CaseStoryBrief({ brief }: { brief: AdminCaseBrief }) {
  const names = useBankNames();
  const badge = brief.outcome ? outcome(brief.outcome) : null;
  const bankName = names[brief.bank] ?? brief.bank;
  const headline =
    brief.kind === "RELEASE"
      ? `${brief.customer_name ?? "Customer"} asked to release frozen funds`
      : brief.stolen_amount
        ? `${brief.customer_name ?? "Customer"} reported ${taka(brief.stolen_amount)} stolen`
        : `${brief.customer_name ?? "Customer"} reported a theft`;

  return (
    <div className="story-brief">
      <div className="line">
        <div className="grow">
          <span className="role-tag">{`Case ${brief.case_id} · ${bankName} · Run ${brief.run_id}`}</span>
          <h3>{headline}</h3>
        </div>
        {brief.stolen_amount ? (
          <strong className="brief-amount">{`${taka(brief.frozen_amount)} frozen`}</strong>
        ) : null}
        {badge ? <Chip tone={badge[1]}>{badge[0]}</Chip> : <Chip tone="working">In progress</Chip>}
      </div>
      {(brief.customer_wrote || brief.report_to_bank || brief.message_to_caller) && (
        <div className="brief-grid">
          {brief.customer_wrote && (
            <div className="brief-box">
              <span className="brief-label">What the customer wrote</span>
              <p>{brief.customer_wrote}</p>
            </div>
          )}
          {(brief.report_to_bank || brief.message_to_caller) && (
            <div className="brief-box">
              <span className="brief-label">
                {brief.report_to_bank ? "Decision summary / bank report" : "Reply sent to customer"}
              </span>
              <p>{plain(brief.report_to_bank ?? brief.message_to_caller ?? "", names)}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

interface SupportingDocsPanelProps {
  steps: FlowStepLike[];
  aiCalls: FlowAiLike[];
  files?: CaseFile[];
  freezeBases?: string[];
  documents?: BankDocument[];
  runKey?: number | null;
  onOpenDoc?: (documentId: string) => void;
}

export function SupportingDocsPanel({
  steps,
  aiCalls,
  files = [],
  freezeBases = [],
  documents = [],
  runKey,
  onOpenDoc,
}: SupportingDocsPanelProps) {
  const names = useBankNames();
  const ruleIds = [...new Set([...steps.flatMap((s) => s.documents ?? []), ...freezeBases])];
  const evidenceIds = [...new Set(steps.flatMap((s) => s.evidence ?? []))];

  return (
    <div className="support-grid" aria-label="Supporting documents, files, and AI models">
      <section className="support-box">
        <div className="support-head">
          <span className="kpi-label">Supporting bank rules</span>
          <small>{ruleIds.length}</small>
        </div>
        {ruleIds.length === 0 ? (
          <p className="soft">No bank freeze rule was needed for this case.</p>
        ) : (
          <ul className="support-list">
            {ruleIds.map((docId) => {
              const doc = findDocument(documents, docId, runKey);
              return (
                <li key={docId}>
                  {doc && onOpenDoc ? (
                    <button type="button" className="doc-link-btn" onClick={() => onOpenDoc(docId)}>
                      <strong>{docId}</strong>
                      <span>{doc.title}</span>
                      <span className="doc-cta">Read →</span>
                    </button>
                  ) : (
                    <div className="doc-readonly">
                      <strong>{docId}</strong>
                      <small>{doc ? doc.title : "Partner bank rule (private)"}</small>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="support-box">
        <div className="support-head">
          <span className="kpi-label">Uploaded files &amp; evidence</span>
          <small>{files.length + evidenceIds.length}</small>
        </div>
        {files.length === 0 && evidenceIds.length === 0 ? (
          <p className="soft">No files or transaction evidence recorded.</p>
        ) : (
          <div className="stack tight">
            {files.length > 0 && (
              <ul className="support-list">
                {files.map((file) => (
                  <li key={file.id} className="file-pill">
                    <span className="file-tag">FILE</span>
                    <strong>{file.name}</strong>
                    {file.content_type && <small>{file.content_type.replace("application/", "").toUpperCase()}</small>}
                  </li>
                ))}
              </ul>
            )}
            {evidenceIds.length > 0 && (
              <div className="evidence-wrap">
                {evidenceIds.map((ev) => (
                  <span key={ev} className="reference">
                    {labelEvidence(plain(ev, names))}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      <section className="support-box">
        <div className="support-head">
          <span className="kpi-label">AI models vs. Code</span>
          <small>{count(aiCalls.length, "AI call")}</small>
        </div>
        <ul className="support-list">
          {aiCalls.map((call) => {
            const info = AI_TASKS[call.task];
            return (
              <li key={call.call_key} className="ai-summary-row">
                <div>
                  <span className="actor-badge ai">{call.model}</span>
                  <small>{info ? info.role : call.task}</small>
                </div>
                <small>{`${call.took_ms} ms · ${dollars(call.cost_usd)}`}</small>
              </li>
            );
          })}
          <li className="ai-summary-row">
            <div>
              <span className="actor-badge code">Rule Engine</span>
              <small>Final freeze / release decision</small>
            </div>
            <small>Deterministic</small>
          </li>
        </ul>
      </section>
    </div>
  );
}

interface PipelineStage {
  label: string;
  actor: Actor;
  who: string;
  detail: string;
  status: "done" | "warn" | "idle";
}

export function CasePipelineRibbon({ steps, aiCalls }: { steps: FlowStepLike[]; aiCalls: FlowAiLike[] }) {
  const names = useBankNames();
  const ordered = [...steps].sort((a, b) => a.step_key - b.step_key);
  const intakeStep = ordered.find((s) => s.kind === "MESSAGE");
  const parseCall = aiCalls.find((c) => c.task === "READ_MESSAGE" || c.task === "READ_FILE");
  const adviceStep = ordered.find((s) => s.kind === "ADVICE");
  const adviceCall = aiCalls.find((c) => c.task === "SECOND_OPINION" || c.task === "CHECK_STORY" || c.task === "CHECK_NOTE");
  const assessSteps = ordered.filter((s) => s.kind === "ASSESS");
  const decisionSteps = ordered.filter((s) => s.kind === "DECISION");
  const bankSteps = ordered.filter((s) => s.kind === "FREEZE" || s.kind === "RELEASE");
  const closeStep = ordered.find((s) => s.kind === "CLOSE");

  const acceptedBank = bankSteps.filter((s) => (s.result ?? "").startsWith("ACCEPTED"));
  const rejectedBank = bankSteps.filter((s) => (s.result ?? "").startsWith("REJECTED"));
  const actionWord = bankSteps.some((s) => s.kind === "RELEASE") ? "release" : "freeze";

  let bankDetail = closeStep ? "No freeze needed" : "Waiting";
  let bankStatus: PipelineStage["status"] = "idle";
  if (acceptedBank.length > 0) {
    bankStatus = "done";
    bankDetail =
      rejectedBank.length > 0
        ? `${count(acceptedBank.length, actionWord)} accepted (after retry)`
        : `${count(acceptedBank.length, actionWord)} accepted`;
  } else if (rejectedBank.length > 0) {
    bankStatus = "warn";
    bankDetail = `${count(rejectedBank.length, actionWord)} refused`;
  } else if (bankSteps.length > 0) {
    bankStatus = "done";
    bankDetail = `${count(bankSteps.length, actionWord)} sent`;
  }

  const lastDecision = decisionSteps[decisionSteps.length - 1];
  const lastAssess = assessSteps[assessSteps.length - 1];

  const stages: PipelineStage[] = [
    {
      label: "1. Intake",
      actor: "customer",
      who: parseCall ? `Customer + ${parseCall.model}` : "Customer",
      detail: intakeStep ? plain(intakeStep.summary, names) : "Waiting",
      status: intakeStep || parseCall ? "done" : "idle",
    },
    {
      label: "2. AI Advice",
      actor: "ai",
      who: adviceCall ? adviceCall.model : "AI Advisor",
      detail: adviceStep?.result
        ? `${adviceStep.result} (advisory only)`
        : adviceCall
          ? `${AI_TASKS[adviceCall.task]?.role ?? "Verified"}`
          : "Not needed",
      status: adviceStep || adviceCall ? "done" : "idle",
    },
    {
      label: "3. Code Decision",
      actor: "code",
      who: "Rule Engine (Code)",
      detail: lastDecision
        ? plain(lastDecision.summary, names)
        : lastAssess?.result
          ? plain(lastAssess.result, names)
          : "Pending",
      status: lastDecision || lastAssess ? "done" : "idle",
    },
    {
      label: "4. Bank Action",
      actor: "bank",
      who: "Bank API",
      detail: bankDetail,
      status: bankStatus,
    },
    {
      label: "5. Outcome",
      actor: "code",
      who: "Rule Engine (Code)",
      detail: closeStep ? plain(closeStep.summary, names) : "In progress",
      status: closeStep ? "done" : "idle",
    },
  ];

  return (
    <ol className="pipeline-ribbon" aria-label="Decision pipeline stages">
      {stages.map((stage, index) => (
        <li key={stage.label} className={`pipeline-stage ${stage.status} actor-border-${stage.actor}`}>
          <div className="stage-head">
            <span className="stage-title">{stage.label}</span>
            <span className={`actor-dot ${stage.actor}`} aria-hidden="true" />
          </div>
          <strong className="stage-who">{stage.who}</strong>
          <span className="stage-detail">{stage.detail}</span>
          {index < stages.length - 1 && (
            <span className="stage-connector" aria-hidden="true">
              →
            </span>
          )}
        </li>
      ))}
    </ol>
  );
}

interface FlowTimelineProps {
  steps: FlowStepLike[];
  aiCalls: FlowAiLike[];
  documents?: BankDocument[];
  runKey?: number | null;
  showCaseMeta?: boolean;
  mergeAiIntoSteps?: boolean;
  defaultNewestFirst?: boolean;
  onOpenDoc?: (documentId: string) => void;
  renderStepBody?: (step: FlowStepLike, index: number) => ReactNode;
}

export function FlowTimeline({
  steps,
  aiCalls,
  documents = [],
  runKey,
  showCaseMeta = false,
  mergeAiIntoSteps = true,
  defaultNewestFirst = false,
  onOpenDoc,
  renderStepBody,
}: FlowTimelineProps) {
  const names = useBankNames();
  const [actorFilter, setActorFilter] = useState<Actor | "all">("all");
  const [newestFirst, setNewestFirst] = useState(defaultNewestFirst);

  const entries = mergeStepsAndAi(steps, aiCalls, mergeAiIntoSteps).sort((a, b) => {
    // Inside a single case (merged), step_key is the authoritative sequence; in global stream, sort by time then seq.
    if (mergeAiIntoSteps && a.kind === "step" && b.kind === "step") {
      return newestFirst ? b.seq - a.seq : a.seq - b.seq;
    }
    const diff = newestFirst ? b.sortAt - a.sortAt : a.sortAt - b.sortAt;
    return diff !== 0 ? diff : newestFirst ? b.seq - a.seq : a.seq - b.seq;
  });

  const counts = {
    all: entries.length,
    ai: entries.filter((e) => e.actor === "ai" || (e.kind === "step" && e.ai.length > 0)).length,
    code: entries.filter((e) => e.actor === "code").length,
    bank: entries.filter((e) => e.actor === "bank").length,
    customer: entries.filter((e) => e.actor === "customer").length,
  };

  const visible =
    actorFilter === "all"
      ? entries
      : actorFilter === "ai"
        ? entries.filter((e) => e.actor === "ai" || (e.kind === "step" && e.ai.length > 0))
        : entries.filter((entry) => entry.actor === actorFilter);

  return (
    <div className="stack">
      <div className="toolbar">
        <div className="filter-pills" role="group" aria-label="Filter flow by actor">
          {(
            [
              ["all", `All (${counts.all})`],
              ["ai", `With AI (${counts.ai})`],
              ["code", `Rule Engine (${counts.code})`],
              ["bank", `Bank API (${counts.bank})`],
              ["customer", `Customer (${counts.customer})`],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              className="pill"
              aria-pressed={actorFilter === key}
              onClick={() => setActorFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="segmented" role="group" aria-label="Timeline order">
          <button type="button" className="pill" aria-pressed={!newestFirst} onClick={() => setNewestFirst(false)}>
            Step 1 → End
          </button>
          <button type="button" className="pill" aria-pressed={newestFirst} onClick={() => setNewestFirst(true)}>
            Newest first
          </button>
        </div>
      </div>

      {visible.length === 0 ? (
        <p className="soft">No steps match this filter.</p>
      ) : (
        <ol className="flow-list">
          {visible.map((entry, idx) => {
            const stepNumber = newestFirst ? visible.length - idx : idx + 1;
            if (entry.kind === "ai") {
              const { call } = entry;
              const { meta, title } = describeAiCall(call.task, call.model);
              return (
                <li key={entry.id} className="flow-item">
                  <div className={`flow-node ${meta.actor}`} aria-hidden="true">
                    {stepNumber}
                  </div>
                  <div className="flow-card actor-card-ai">
                    <div className="line">
                      <span className="actor-badge ai">{meta.who}</span>
                      <span className="role-tag">{meta.role}</span>
                      {call.error ? <Chip tone="urgent">Fallback triggered</Chip> : null}
                      <time className="flow-time" dateTime={call.at}>
                        {clock(call.at)}
                      </time>
                    </div>
                    <h3>{title}</h3>
                    <p className="soft">
                      {`${call.took_ms.toLocaleString("en-US")} ms · ${dollars(call.cost_usd)}`}
                      {showCaseMeta && call.case_id ? ` · Case ${call.case_id}` : ""}
                      {showCaseMeta && call.bank ? ` · ${names[call.bank] ?? call.bank}` : ""}
                      {showCaseMeta && call.run_id ? ` · ${call.run_id}` : ""}
                    </p>
                    {call.error && <p className="problem">Error: {call.error}</p>}
                  </div>
                </li>
              );
            }

            const { step, ai } = entry;
            const bankName = step.bank ? names[step.bank] ?? step.bank : null;
            const meta = actorOfStep(step.kind, bankName, ai);
            return (
              <li key={entry.id} className="flow-item">
                <div className={`flow-node ${meta.actor}`} aria-hidden="true">
                  {stepNumber}
                </div>
                <div className={`flow-card actor-card-${meta.actor}`}>
                  <div className="line">
                    <span className={`actor-badge ${meta.actor}`}>{meta.who}</span>
                    <span className="role-tag">{meta.role}</span>
                    <time className="flow-time" dateTime={step.at}>
                      {clock(step.at)}
                    </time>
                  </div>
                  {renderStepBody ? (
                    renderStepBody(step, idx)
                  ) : (
                    <DefaultStepBody
                      step={step}
                      documents={documents}
                      runKey={runKey}
                      showCaseMeta={showCaseMeta}
                      onOpenDoc={onOpenDoc}
                    />
                  )}
                  {ai.length > 0 && (
                    <div className="ai-attached">
                      {ai.map((call) => {
                        const info = AI_TASKS[call.task];
                        return (
                          <span key={call.call_key} className="ai-inline-pill">
                            <strong>{call.model}</strong>
                            <span>{info ? info.role : call.task}</span>
                            <span>{`${call.took_ms} ms · ${dollars(call.cost_usd)}`}</span>
                          </span>
                        );
                      })}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

function DefaultStepBody({
  step,
  documents,
  runKey,
  showCaseMeta,
  onOpenDoc,
}: {
  step: FlowStepLike;
  documents: BankDocument[];
  runKey?: number | null;
  showCaseMeta: boolean;
  onOpenDoc?: (documentId: string) => void;
}) {
  const names = useBankNames();
  const verdict = VERDICTS.find(([start]) => step.result?.startsWith(start));
  const details = verdict
    ? step.result
        ?.slice(verdict[0].length)
        .replace(/^[:\s]+/, "")
        .replace(/^\(score (-?\d+)\)$/, "Score $1. Code freezes from score 3.")
    : step.result;

  return (
    <div className="stack tight">
      <div className="line">
        <h3 className="grow">{plain(step.summary, names)}</h3>
        {verdict && <Chip tone={verdict[2]}>{verdict[1]}</Chip>}
      </div>
      {details && <p>{capital(plain(details, names))}</p>}
      {step.reason && <p className="soft">{capital(plain(step.reason, names))}.</p>}
      {step.documents && step.documents.length > 0 && (
        <div className="line">
          <small>Supporting rule</small>
          {[...new Set(step.documents)].map((docId) =>
            onOpenDoc && findDocument(documents, docId, runKey) ? (
              <button key={docId} type="button" className="rule-chip-btn" onClick={() => onOpenDoc(docId)}>
                {`${docId} · Read`}
              </button>
            ) : (
              <span key={docId} className="reference" title="Partner bank rule">
                {docId}
              </span>
            ),
          )}
        </div>
      )}
      {step.evidence && step.evidence.length > 0 && (
        <div className="line">
          <small>Evidence</small>
          {[...new Set(step.evidence)].map((ev) => (
            <span key={ev} className="reference">
              {labelEvidence(plain(ev, names))}
            </span>
          ))}
        </div>
      )}
      {step.unsure && <p className="doubt">Unsure: {plain(step.unsure, names)}</p>}
      {showCaseMeta && (
        <p className="soft">
          {step.case_id ? `Case ${step.case_id}` : "General event"}
          {step.bank && ` · ${names[step.bank] ?? step.bank}`}
          {step.run_id && ` · ${step.run_id}`}
        </p>
      )}
    </div>
  );
}

/** Narrow helper for CasePage to pass a typed Step into StepBody. */
export function asCaseStep(step: FlowStepLike): Step {
  return step as Step;
}
