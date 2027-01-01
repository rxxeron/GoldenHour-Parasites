import { useState } from "react";
import type {
  ActivityAiCall,
  ActivityStep,
  AdminActivity,
  AdminCaseBrief,
  AdminCosts,
  AdminFailures,
  BankDocument,
  BankMoney,
  Officer,
  Refusal,
  RunNetwork,
} from "../api";
import { BankNetwork } from "../BankNetwork";
import { Chip } from "../Chip";
import {
  CasePipelineRibbon,
  CaseStoryBrief,
  FlowTimeline,
  ResponsibilityStrip,
  SupportingDocsPanel,
} from "../DecisionFlow";
import { DocumentModal } from "../DocumentModal";
import { EvidenceContext, EvidenceModal } from "../Evidence";
import { ListNote } from "../ListNote";
import { LiveBadge } from "../LiveBadge";
import { addUp, MoneyBar, MoneyHeadline } from "../MoneyBar";
import { LIVE, SLOW, useLoaded } from "../useLoaded";
import { useRun } from "../useRun";
import { capital, clock, count, dollars, outcome, percent, plain, sentence, taka, type Tone, useBankNames } from "../words";

export function Activity() {
  const money = useLoaded<BankMoney[]>("/admin/money", LIVE);
  const [scopeAllRuns, setScopeAllRuns] = useState(false);
  const [openDocId, setOpenDocId] = useState<string | null>(null);

  const { rows, picker, selectedRunId, selectedRunKey } = useRun(money.data);
  const activityPath =
    !scopeAllRuns && selectedRunKey !== undefined ? `/admin/activity?run_key=${selectedRunKey}` : "/admin/activity";

  const activity = useLoaded<AdminActivity>(activityPath, LIVE);
  const failures = useLoaded<AdminFailures>("/admin/failures", LIVE);
  const refusals = useLoaded<Refusal[]>("/admin/refusals", LIVE);
  const network = useLoaded<RunNetwork[]>("/admin/network", LIVE);
  const costs = useLoaded<AdminCosts>("/admin/costs", SLOW);
  const officers = useLoaded<Officer[]>("/admin/officers", SLOW);
  const docs = useLoaded<BankDocument[]>("/admin/documents");

  const most = Math.max(...rows.map((bank) => bank.stolen), 1);
  const totalMoney = addUp(rows);
  const totalCases = rows.reduce((sum, bank) => sum + bank.cases, 0);
  const openCases = rows.reduce((sum, bank) => sum + bank.open_cases, 0);
  const closedCases = Math.max(0, totalCases - openCases);
  const pendingOfficers = officers.data?.filter((officer) => !officer.approved).length ?? 0;

  const allTroubles = [
    ...(failures.data?.events.map(fromEvent) ?? []),
    ...(failures.data?.llm_errors.map(fromModel) ?? []),
    ...(refusals.data?.map(fromBank) ?? []),
  ].sort((a, b) => b.at.localeCompare(a.at));

  const scopedTroubles =
    scopeAllRuns || selectedRunKey === undefined
      ? allTroubles
      : allTroubles.filter((trouble) => trouble.runKey === null || trouble.runKey === selectedRunKey);
  const unresolvedCount = scopedTroubles.filter((trouble) => trouble.status[1] === "urgent").length;

  const liveError = (money.error ?? activity.error ?? failures.error ?? refusals.error ?? network.error)?.message;

  function refreshAll() {
    void Promise.all([
      money.reload(),
      activity.reload(),
      failures.reload(),
      refusals.reload(),
      costs.reload(),
      officers.reload(),
      network.reload(),
    ]);
  }

  // Run-scoped case AI spend when viewing a single run; global spend when viewing all runs.
  const runCaseCosts =
    !scopeAllRuns && selectedRunKey !== undefined && costs.data
      ? costs.data.by_case.filter((item) => item.run_key === selectedRunKey)
      : null;
  const runCaseSpend = runCaseCosts ? runCaseCosts.reduce((sum, item) => sum + item.cost_usd, 0) : null;
  const runCaseCalls = runCaseCosts ? runCaseCosts.reduce((sum, item) => sum + item.calls, 0) : null;
  const perCaseCost =
    costs.data && costs.data.by_case.length > 0
      ? (costs.data.total_cost_usd - costs.data.unassigned_cost_usd) / costs.data.by_case.length
      : null;

  return (
    <>
      <div className="toolbar">
        <div className="line">
          {picker}
          {selectedRunId && (
            <div className="segmented" role="group" aria-label="Feed scope">
              <button
                type="button"
                className="pill"
                aria-pressed={!scopeAllRuns}
                onClick={() => setScopeAllRuns(false)}
              >
                {`Run ${selectedRunId}`}
              </button>
              <button
                type="button"
                className="pill"
                aria-pressed={scopeAllRuns}
                onClick={() => setScopeAllRuns(true)}
              >
                All runs
              </button>
            </div>
          )}
        </div>
        <LiveBadge updatedAt={money.updatedAt ?? activity.updatedAt} error={liveError} onRefresh={refreshAll} />
      </div>

      <ListNote list={money} empty="No run has started yet." />

      {rows.length > 0 && (
        <>
          <section className="kpi-grid" aria-label="Key metrics">
            <article className="kpi-card accent-blue">
              <span className="kpi-label">Recovery rate</span>
              <strong className="kpi-value">{percent(totalMoney.frozen, totalMoney.stolen)}</strong>
              <span className="kpi-sub">
                {totalMoney.stolen > 0
                  ? `${taka(totalMoney.frozen)} of ${taka(totalMoney.stolen)} frozen`
                  : "No stolen money reported"}
                {totalMoney.for_now > 0 ? ` · ${taka(totalMoney.for_now)} temp` : ""}
              </span>
            </article>

            <article className={`kpi-card ${openCases > 0 ? "accent-gold" : "accent-good"}`}>
              <span className="kpi-label">{selectedRunId ? `Cases in ${selectedRunId}` : "Cases"}</span>
              <strong className="kpi-value">{totalCases}</strong>
              <span className="kpi-sub">
                {closedCases} closed · {openCases > 0 ? <strong>{openCases} open</strong> : "0 open"}
              </span>
            </article>

            <article className={`kpi-card ${unresolvedCount > 0 ? "accent-urgent" : "accent-good"}`}>
              <span className="kpi-label">System health</span>
              <strong className="kpi-value">
                {unresolvedCount === 0 ? "All clear" : count(unresolvedCount, "issue")}
              </strong>
              <span className="kpi-sub">
                {pendingOfficers > 0 ? (
                  <a href="#/banks">{`${count(pendingOfficers, "officer")} waiting for approval`}</a>
                ) : scopedTroubles.length === 0 ? (
                  "0 failures or refusals"
                ) : (
                  `${count(scopedTroubles.length, "resolved notice")}`
                )}
              </span>
            </article>

            <article className="kpi-card">
              <span className="kpi-label">
                {runCaseSpend !== null
                  ? `AI spend (${selectedRunId || "selected run"} cases)`
                  : "AI spend (all runs)"}
              </span>
              <strong className="kpi-value">
                {costs.data ? dollars(runCaseSpend !== null ? runCaseSpend : costs.data.total_cost_usd) : "—"}
              </strong>
              <span className="kpi-sub">
                {costs.data ? (
                  runCaseSpend !== null && runCaseCalls !== null ? (
                    <>
                      {`${count(runCaseCalls, "call")} · ${dollars(costs.data.total_cost_usd)} all runs · `}
                      <a href="#/costs">Details</a>
                    </>
                  ) : (
                    <>
                      {perCaseCost !== null ? `${dollars(perCaseCost)}/case · ` : ""}
                      {`${count(costs.data.total_calls, "call")} · `}
                      <a href="#/costs">Details</a>
                    </>
                  )
                ) : (
                  "Loading cost summary…"
                )}
              </span>
            </article>
          </section>

          <section className="card stack">
            <MoneyHeadline money={totalMoney} />
          </section>

          <section className="card stack tight">
            <div className="line">
              <h2 className="grow">Bank by bank</h2>
              <small>{count(rows.filter((bank) => bank.cases > 0).length, "active bank")}</small>
            </div>
            <ul className="rows">
              {rows.map((bank) => (
                <li key={bank.bank} className="row activity">
                  <div>
                    <h3>{bank.name}</h3>
                    <small>
                      {count(bank.cases, "case")}
                      {bank.open_cases > 0 && ` · ${bank.open_cases} open`}
                    </small>
                  </div>
                  <div className="bar-track">
                    <div style={{ width: `${(100 * bank.stolen) / most}%` }}>
                      {bank.stolen > 0 && <MoneyBar money={bank} />}
                    </div>
                  </div>
                  <div className="bank-amount">
                    <strong>
                      {bank.stolen > 0
                        ? `${bank.frozen.toLocaleString("en-US")} of ${taka(bank.stolen)}`
                        : "Nothing stolen"}
                    </strong>
                    {bank.stolen > 0 && (
                      <Chip tone={bank.frozen >= bank.stolen ? "good" : bank.frozen > 0 ? "working" : "plain"}>
                        {percent(bank.frozen, bank.stolen)}
                      </Chip>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}

      <BankNetwork networks={network.data} selectedRunKey={selectedRunKey} />

      <DecisionFlowSection
        steps={activity.data?.recent_steps}
        aiCalls={activity.data?.recent_ai_calls}
        cases={activity.data?.recent_cases}
        documents={docs.data ?? []}
        selectedRunKey={scopeAllRuns ? undefined : selectedRunKey}
        selectedRunId={scopeAllRuns ? undefined : selectedRunId}
        error={activity.error?.message}
        onOpenDoc={setOpenDocId}
      />

      <Failures
        troubles={scopedTroubles}
        isLoaded={Boolean(failures.data && refusals.data)}
        error={(failures.error ?? refusals.error)?.message}
        scopeLabel={scopeAllRuns || !selectedRunId ? "any run" : `run ${selectedRunId}`}
      />

      <DocumentModal
        documentId={openDocId}
        runKey={scopeAllRuns ? undefined : selectedRunKey}
        documents={docs.data ?? []}
        onClose={() => setOpenDocId(null)}
      />
    </>
  );
}

interface CaseFlowGroup {
  key: string;
  caseKey: number | null;
  caseId: string;
  bank: string | null;
  runKey: number | null;
  runId: string;
  steps: ActivityStep[];
  aiCalls: ActivityAiCall[];
  outcomeCode: string | null;
  latestAt: number;
}

function DecisionFlowSection({
  steps,
  aiCalls,
  cases,
  documents,
  selectedRunKey,
  selectedRunId,
  error,
  onOpenDoc,
}: {
  steps?: ActivityStep[];
  aiCalls?: ActivityAiCall[];
  cases?: AdminCaseBrief[];
  documents: BankDocument[];
  selectedRunKey?: number;
  selectedRunId?: string;
  error?: string;
  onOpenDoc: (documentId: string) => void;
}) {
  const names = useBankNames();
  const [view, setView] = useState<"cases" | "stream">("cases");
  const [chosenGroup, setChosenGroup] = useState<string>();
  const [openEvidenceId, setOpenEvidenceId] = useState<string | null>(null);
  const evidenceOf = (caseKey: number | null) =>
    caseKey === null ? null : { caseKey, isAdmin: true, isHome: true, open: setOpenEvidenceId };

  const briefByCase = new Map((cases ?? []).map((item) => [item.case_key, item]));
  const scopedSteps = (steps ?? []).filter((step) => selectedRunKey === undefined || step.run_key === selectedRunKey);
  const scopedAi = (aiCalls ?? []).filter(
    (call) => selectedRunKey === undefined || call.run_key === null || call.run_key === selectedRunKey,
  );

  const byCase = new Map<string, CaseFlowGroup>();
  for (const step of scopedSteps) {
    const key = step.case_key ? `case-${step.case_key}` : `general-${step.run_key}`;
    const existing = byCase.get(key) ?? {
      key,
      caseKey: step.case_key,
      caseId: step.case_id ?? "General / No case",
      bank: step.bank,
      runKey: step.run_key,
      runId: step.run_id,
      steps: [],
      aiCalls: [],
      outcomeCode: null,
      latestAt: 0,
    };
    existing.steps.push(step);
    existing.latestAt = Math.max(existing.latestAt, Date.parse(step.recorded_at ?? step.at) || 0);
    if (step.kind === "CLOSE") {
      const match = step.summary.match(/\bClosed as ([A-Z_]+)/);
      if (match?.[1]) existing.outcomeCode = match[1];
    }
    byCase.set(key, existing);
  }
  for (const call of scopedAi) {
    const key = call.case_key ? `case-${call.case_key}` : `general-${call.run_key ?? "shared"}`;
    const existing = byCase.get(key) ?? {
      key,
      caseKey: call.case_key,
      caseId: call.case_id ?? "General AI & Q&A",
      bank: call.bank,
      runKey: call.run_key,
      runId: call.run_id ?? "Shared",
      steps: [],
      aiCalls: [],
      outcomeCode: null,
      latestAt: 0,
    };
    existing.aiCalls.push(call);
    existing.latestAt = Math.max(existing.latestAt, Date.parse(call.at) || 0);
    byCase.set(key, existing);
  }

  const groups = [...byCase.values()].sort((a, b) => {
    if (a.caseKey !== null && b.caseKey === null) return -1;
    if (a.caseKey === null && b.caseKey !== null) return 1;
    return b.latestAt - a.latestAt;
  });

  const activeGroup = groups.find((group) => group.key === chosenGroup) ?? groups[0];

  return (
    <section className="card stack">
      <div className="toolbar">
        <div className="stack tight">
          <h2>Decision &amp; AI flow</h2>
          <p className="soft">
            Trace every step in order — see which AI model parsed or advised, what the Rule Engine decided, and how each
            bank responded.
          </p>
        </div>
        <div className="segmented" role="group" aria-label="Flow view mode">
          <button type="button" className="pill" aria-pressed={view === "cases"} onClick={() => setView("cases")}>
            By case (flow)
          </button>
          <button type="button" className="pill" aria-pressed={view === "stream"} onClick={() => setView("stream")}>
            All activity (stream)
          </button>
        </div>
      </div>

      <ResponsibilityStrip />

      {error && <p className="problem">{error}</p>}
      {!error && steps && scopedSteps.length === 0 && scopedAi.length === 0 && (
        <p className="soft">No steps or AI calls recorded for {selectedRunId ? `run ${selectedRunId}` : "any run"}.</p>
      )}

      {view === "cases" && groups.length > 0 && activeGroup && (
        <div className="stack">
          <div className="case-tabs" role="tablist" aria-label="Select a case to trace">
            {groups.map((group) => {
              const isSelected = group.key === activeGroup.key;
              const badge = group.outcomeCode ? outcome(group.outcomeCode) : null;
              return (
                <button
                  key={group.key}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  className={isSelected ? "case-tab active" : "case-tab"}
                  onClick={() => setChosenGroup(group.key)}
                >
                  <div className="line">
                    <strong>{group.caseKey ? `Case ${group.caseId}` : group.caseId}</strong>
                    {badge && <Chip tone={badge[1]}>{badge[0]}</Chip>}
                  </div>
                  <small>
                    {group.bank ? `${names[group.bank] ?? group.bank} · ` : ""}
                    {group.runId} · {count(group.steps.length, "step")} · {count(group.aiCalls.length, "AI call")}
                  </small>
                </button>
              );
            })}
          </div>

          {activeGroup.caseKey !== null && briefByCase.get(activeGroup.caseKey) && (
            <CaseStoryBrief brief={briefByCase.get(activeGroup.caseKey)!} />
          )}

          {activeGroup.caseKey !== null && (
            <CasePipelineRibbon steps={activeGroup.steps} aiCalls={activeGroup.aiCalls} />
          )}

          <EvidenceContext value={evidenceOf(activeGroup.caseKey)}>
            {activeGroup.caseKey !== null && (
              <SupportingDocsPanel
                steps={activeGroup.steps}
                aiCalls={activeGroup.aiCalls}
                files={briefByCase.get(activeGroup.caseKey)?.files}
                freezeBases={briefByCase.get(activeGroup.caseKey)?.freezes.map((f) => f.basis)}
                documents={documents}
                runKey={activeGroup.runKey}
                onOpenDoc={onOpenDoc}
              />
            )}

            <FlowTimeline
              key={`${activeGroup.key}-${selectedRunKey ?? "all"}`}
              steps={activeGroup.steps}
              aiCalls={activeGroup.aiCalls}
              documents={documents}
              runKey={activeGroup.runKey}
              mergeAiIntoSteps={activeGroup.caseKey !== null}
              defaultNewestFirst={false}
              onOpenDoc={onOpenDoc}
            />
            {openEvidenceId && <EvidenceModal evidenceId={openEvidenceId} onClose={() => setOpenEvidenceId(null)} />}
          </EvidenceContext>
        </div>
      )}

      {view === "stream" && (scopedSteps.length > 0 || scopedAi.length > 0) && (
        <FlowTimeline
          key={`stream-${selectedRunKey ?? "all"}`}
          steps={scopedSteps}
          aiCalls={scopedAi}
          documents={documents}
          runKey={selectedRunKey}
          mergeAiIntoSteps={false}
          showCaseMeta
          defaultNewestFirst={true}
          onOpenDoc={onOpenDoc}
        />
      )}
    </section>
  );
}

interface Trouble {
  at: string;
  title: string;
  detail: string;
  runKey: number | null;
  run: string | null;
  status: [string, Tone];
}

function Failures({
  troubles,
  isLoaded,
  error,
  scopeLabel,
}: {
  troubles: Trouble[];
  isLoaded: boolean;
  error?: string;
  scopeLabel: string;
}) {
  const names = useBankNames();

  return (
    <section className="card stack tight">
      <div className="line">
        <h2 className="grow">What failed</h2>
        <small>{troubles.length === 0 ? "Healthy" : count(troubles.length, "item")}</small>
      </div>
      {error && <p className="problem">{error}</p>}
      {isLoaded && troubles.length === 0 && (
        <div className="empty-good">
          <strong>All clear</strong>
          <p className="soft">No event errors, model failures, or bank refusals in {scopeLabel}.</p>
        </div>
      )}
      {troubles.length > 0 && (
        <ul className="rows">
          {troubles.map((trouble, index) => (
            <li key={index} className="step">
              <time dateTime={trouble.at}>{clock(trouble.at)}</time>
              <div className="line">
                <div className="grow">
                  <h3>{plain(trouble.title, names)}</h3>
                  <p className="soft">
                    {capital(plain(trouble.detail, names))}
                    {trouble.run && ` (run ${trouble.run})`}
                  </p>
                </div>
                <Chip tone={trouble.status[1]}>{trouble.status[0]}</Chip>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function fromEvent(event: AdminFailures["events"][number]): Trouble {
  return {
    at: event.at,
    title: `We had trouble with event ${event.n}`,
    detail: `${event.error}. Tried ${count(event.attempts, "time")}`,
    runKey: event.run_key,
    run: event.run_id,
    status: event.handled ? ["Solved", "good"] : ["Trying again", "urgent"],
  };
}

function fromModel(call: AdminFailures["llm_errors"][number]): Trouble {
  return {
    at: call.called_at,
    title: `${call.model} gave no usable answer`,
    detail: `${sentence(call.task)}: ${call.error}`,
    runKey: call.run_key,
    run: call.run_id,
    status: ["Answer not used", "plain"],
  };
}

function fromBank(refusal: Refusal): Trouble {
  return {
    at: refusal.at,
    title: `A bank refused: ${refusal.summary}`,
    detail: refusal.result.replace(/^REJECTED:?\s*/, ""),
    runKey: refusal.run_key,
    run: refusal.run_id,
    status: refusal.solved ? ["Solved", "good"] : ["Refused", "urgent"],
  };
}
