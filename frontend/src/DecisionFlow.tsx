import { type ReactNode, useState } from "react";
import type { ActivityAiCall, AiCall, Step } from "./api";
import { Chip } from "./Chip";
import { capital, clock, dollars, plain, type Tone, useBankNames } from "./words";

export type Actor = "ai" | "code" | "bank" | "customer" | "system";

export interface ActorMeta {
  actor: Actor;
  who: string;
  role: string;
  short: string;
}

export const AI_TASKS: Record<string, { label: string; role: string }> = {
  READ_MESSAGE: { label: "Parsed caller message into structured facts", role: "Fact extraction" },
  READ_FILE: { label: "Read receipt or police report", role: "Document OCR" },
  CHECK_FILE: { label: "Double-checked numbers in scan", role: "Cross-check" },
  COPY_DOCUMENT: { label: "Transcribed scanned bank document", role: "Rule digitization" },
  READ_RULE: { label: "Interpreted bank rule change", role: "Rule analysis" },
  CHOOSE_DOCUMENTS: { label: "Selected relevant bank rules", role: "Retrieval" },
  ANSWER_QUESTION: { label: "Drafted customer question answer", role: "Drafting" },
  CHECK_STORY: { label: "Verified caller explanation against records", role: "Story check" },
  SECOND_OPINION: { label: "Estimated theft likelihood", role: "Advisory only" },
};

export function actorOfStep(kind: string, bankName?: string | null): ActorMeta {
  switch (kind) {
    case "ADVICE":
      return { actor: "ai", who: "AI Advisor", role: "Advisory only", short: "AI" };
    case "ASSESS":
      return { actor: "code", who: "Rule Engine (Code)", role: "Account scoring", short: "Code" };
    case "DECISION":
      return { actor: "code", who: "Rule Engine (Code)", role: "Final decision", short: "Code" };
    case "CLOSE":
      return { actor: "code", who: "Rule Engine (Code)", role: "Case closed", short: "Code" };
    case "FREEZE":
    case "RELEASE":
      return {
        actor: "bank",
        who: bankName ? `Bank API · ${bankName}` : "Bank API",
        role: kind === "FREEZE" ? "Freeze execution" : "Release execution",
        short: "Bank",
      };
    case "MESSAGE":
    case "ANSWER":
    case "FILE":
    case "NOTE":
      return {
        actor: "customer",
        who: "Customer",
        role: kind === "MESSAGE" ? "Initial report" : kind === "ANSWER" ? "Follow-up reply" : "Evidence",
        short: "User",
      };
    default:
      return { actor: "system", who: "Golden Hour System", role: "Notification", short: "Sys" };
  }
}

export function describeAiCall(task: string, model: string): { meta: ActorMeta; title: string } {
  const info = AI_TASKS[task] ?? { label: task.replaceAll("_", " ").toLowerCase(), role: "AI task" };
  return {
    meta: {
      actor: "ai",
      who: `AI · ${model}`,
      role: info.role,
      short: "AI",
    },
    title: info.label,
  };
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
  | { id: string; sortAt: number; displayAt: string; actor: Actor; kind: "step"; step: FlowStepLike }
  | { id: string; sortAt: number; displayAt: string; actor: "ai"; kind: "ai"; call: FlowAiLike };

const VERDICTS: [start: string, words: string, tone: Tone][] = [
  ["CRIMINAL", "Looks criminal", "urgent"],
  ["HONEST", "Looks honest", "good"],
  ["UNSURE", "Unsure", "unsure"],
  ["ACCEPTED", "Accepted", "good"],
  ["REJECTED", "Refused", "urgent"],
];

export function ResponsibilityStrip() {
  return (
    <div className="responsibility-strip" aria-label="Who makes decisions">
      <span className="actor-badge ai">AI Models</span>
      <span className="soft">extract facts &amp; advise</span>
      <span className="flow-arrow" aria-hidden="true">→</span>
      <span className="actor-badge code">Rule Engine (Code)</span>
      <span className="soft">makes every freeze/release decision</span>
      <span className="flow-arrow" aria-hidden="true">→</span>
      <span className="actor-badge bank">Bank API</span>
      <span className="soft">executes action</span>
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
  const intakeStep = steps.find((s) => s.kind === "MESSAGE");
  const parseCall = aiCalls.find((c) => c.task === "READ_MESSAGE" || c.task === "READ_FILE");
  const adviceStep = steps.find((s) => s.kind === "ADVICE");
  const adviceCall = aiCalls.find((c) => c.task === "SECOND_OPINION" || c.task === "CHECK_STORY");
  const assessStep = steps.find((s) => s.kind === "ASSESS");
  const decisionStep = steps.find((s) => s.kind === "DECISION");
  const bankStep = steps.find((s) => s.kind === "FREEZE" || s.kind === "RELEASE");
  const closeStep = steps.find((s) => s.kind === "CLOSE");

  const stages: PipelineStage[] = [
    {
      label: "1. Intake",
      actor: parseCall ? "ai" : "customer",
      who: parseCall ? `Customer + ${parseCall.model}` : "Customer",
      detail: intakeStep ? plain(intakeStep.summary, names) : parseCall ? "Message parsed" : "Pending",
      status: intakeStep || parseCall ? "done" : "idle",
    },
    {
      label: "2. AI Check",
      actor: "ai",
      who: adviceCall ? adviceCall.model : "AI Advisor",
      detail: adviceStep?.result
        ? `${adviceStep.result} (advisory)`
        : adviceCall
          ? `${AI_TASKS[adviceCall.task]?.role ?? "Advised"} (${adviceCall.took_ms} ms)`
          : "Not needed",
      status: adviceStep || adviceCall ? "done" : "idle",
    },
    {
      label: "3. Code Decision",
      actor: "code",
      who: "Rule Engine (Code)",
      detail: decisionStep
        ? plain(decisionStep.summary, names)
        : assessStep?.result
          ? plain(assessStep.result, names)
          : "Pending",
      status: decisionStep || assessStep ? "done" : "idle",
    },
    {
      label: "4. Bank Action",
      actor: "bank",
      who: "Bank API",
      detail: bankStep
        ? `${bankStep.kind === "RELEASE" ? "Release" : "Freeze"}: ${bankStep.result ?? "Sent"}`
        : closeStep
          ? "No freeze needed"
          : "Waiting",
      status: bankStep
        ? (bankStep.result ?? "").startsWith("REJECTED")
          ? "warn"
          : "done"
        : "idle",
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
  showCaseMeta?: boolean;
  defaultNewestFirst?: boolean;
  renderStepBody?: (step: FlowStepLike, index: number) => ReactNode;
}

export function FlowTimeline({
  steps,
  aiCalls,
  showCaseMeta = false,
  defaultNewestFirst = false,
  renderStepBody,
}: FlowTimelineProps) {
  const names = useBankNames();
  const [actorFilter, setActorFilter] = useState<Actor | "all">("all");
  const [newestFirst, setNewestFirst] = useState(defaultNewestFirst);

  const entries: TimelineEntry[] = [
    ...steps.map((step): TimelineEntry => {
      const meta = actorOfStep(step.kind, step.bank ? names[step.bank] ?? step.bank : null);
      return {
        id: `step-${step.step_key}`,
        sortAt: Date.parse(step.recorded_at ?? step.at) || 0,
        displayAt: step.at,
        actor: meta.actor,
        kind: "step",
        step,
      };
    }),
    ...aiCalls.map((call): TimelineEntry => ({
      id: `ai-${call.call_key}`,
      sortAt: Date.parse(call.at) || 0,
      displayAt: call.at,
      actor: "ai",
      kind: "ai",
      call,
    })),
  ].sort((a, b) => (newestFirst ? b.sortAt - a.sortAt : a.sortAt - b.sortAt));

  const counts = {
    all: entries.length,
    ai: entries.filter((e) => e.actor === "ai").length,
    code: entries.filter((e) => e.actor === "code").length,
    bank: entries.filter((e) => e.actor === "bank").length,
    customer: entries.filter((e) => e.actor === "customer").length,
  };

  const visible = actorFilter === "all" ? entries : entries.filter((entry) => entry.actor === actorFilter);

  return (
    <div className="stack">
      <div className="toolbar">
        <div className="filter-pills" role="group" aria-label="Filter flow by actor">
          {(
            [
              ["all", `All (${counts.all})`],
              ["ai", `AI (${counts.ai})`],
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
            Flow order (1 → N)
          </button>
          <button type="button" className="pill" aria-pressed={newestFirst} onClick={() => setNewestFirst(true)}>
            Newest first
          </button>
        </div>
      </div>

      {visible.length === 0 ? (
        <p className="soft">No entries match this actor filter.</p>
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
                      {call.error ? <Chip tone="urgent">Fallback triggered</Chip> : <Chip tone="good">Completed</Chip>}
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

            const { step } = entry;
            const bankName = step.bank ? names[step.bank] ?? step.bank : null;
            const meta = actorOfStep(step.kind, bankName);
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
                    <DefaultStepBody step={step} showCaseMeta={showCaseMeta} />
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

function DefaultStepBody({ step, showCaseMeta }: { step: FlowStepLike; showCaseMeta: boolean }) {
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
          <small>Bank rule</small>
          {[...new Set(step.documents)].map((doc) => (
            <span key={doc} className="reference">
              {doc}
            </span>
          ))}
        </div>
      )}
      {step.evidence && step.evidence.length > 0 && (
        <div className="line">
          <small>Evidence</small>
          {[...new Set(step.evidence)].map((ev) => (
            <span key={ev} className="reference">
              {ev}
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

/** Narrow helper for CasePage to pass a typed Step into StepRow. */
export function asCaseStep(step: FlowStepLike): Step {
  return step as Step;
}
