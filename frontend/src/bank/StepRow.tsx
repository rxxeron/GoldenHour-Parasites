import { type SyntheticEvent, useState } from "react";
import { ApiError, type BankDocument, post, type ShouldBe, type Step } from "../api";
import { Chip } from "../Chip";
import { findDocument } from "../DocumentModal";
import { EvidenceChip } from "../Evidence";
import { capital, clock, plain, type Tone, useBankNames } from "../words";

const CAN_BE_WRONG = new Set(["ASSESS", "DECISION", "CLOSE"]);

const VERDICTS: [start: string, words: string, tone: Tone][] = [
  ["CRIMINAL", "Looks criminal", "urgent"],
  ["HONEST", "Looks honest", "good"],
  ["UNSURE", "Unsure", "unsure"],
  ["ACCEPTED", "Accepted", "good"],
  ["REJECTED", "Refused", "urgent"],
];

interface StepRowProps {
  caseKey: number;
  step: Step;
  onCorrected: () => Promise<void>;
  documents?: BankDocument[];
  runKey?: number | null;
  onOpenDoc?: (documentId: string) => void;
}

const OWNERS: Record<ShouldBe, string> = { HONEST: "an honest person", CRIMINAL: "a criminal" };

/** What the officer can say about a checked account: anything but what we said ourselves. */
function otherVerdicts(step: Step): ShouldBe[] {
  if (!step.can_teach) return [];
  return (["HONEST", "CRIMINAL"] as const).filter((verdict) => !step.result?.startsWith(verdict));
}

/** Step body inside a FlowTimeline node, with officer correction controls and learned lessons. */
export function StepBody({ caseKey, step, onCorrected, documents = [], runKey, onOpenDoc }: StepRowProps) {
  const names = useBankNames();
  const [isCorrecting, setIsCorrecting] = useState(false);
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
      <References name="Supporting rule" items={step.documents} documents={documents} runKey={runKey} onOpenDoc={onOpenDoc} />
      {step.evidence.length > 0 && (
        <div className="line">
          <small>Evidence</small>
          {[...new Set(step.evidence)].map((id) => (
            <EvidenceChip key={id} id={id} />
          ))}
        </div>
      )}
      {step.unsure && <p className="doubt">Unsure: {plain(step.unsure, names)}</p>}
      {step.learned_from && (
        <div className="panel blue">
          <div className="line">
            <span className="actor-badge officer">Bank Officer (Human)</span>
            <span className="role-tag">Prior lesson applied</span>
          </div>
          <strong>
            We used your bank's correction from{" "}
            <a href={`#/cases/${step.learned_from.case_key}`}>
              {step.learned_from.case_id} in run {step.learned_from.run_id}
            </a>
          </strong>
          <p>{step.learned_from.why}</p>
        </div>
      )}
      {step.corrections.map((correction) => (
        <div key={correction.correction_key} className="panel blue">
          <div className="line">
            <span className="actor-badge officer">{`Officer · ${correction.written_by}`}</span>
            <span className="role-tag">Human override</span>
          </div>
          <p>{correction.why}</p>
          {correction.should_be && <p>The owner is {OWNERS[correction.should_be]}.</p>}
        </div>
      ))}
      {isCorrecting ? (
        <CorrectionForm caseKey={caseKey} step={step} onSaved={onCorrected} onClose={() => setIsCorrecting(false)} />
      ) : (
        CAN_BE_WRONG.has(step.kind) && (
          <div>
            <button className="compact" onClick={() => setIsCorrecting(true)}>
              This was wrong
            </button>
          </div>
        )
      )}
    </div>
  );
}

/** One thing we did, with its time, result, reason, documents, evidence and doubt. */
export function StepRow(props: StepRowProps) {
  return (
    <li className="step">
      <time dateTime={props.step.at}>{clock(props.step.at)}</time>
      <StepBody {...props} />
    </li>
  );
}

function References({
  name,
  items,
  documents = [],
  runKey,
  onOpenDoc,
}: {
  name: string;
  items: string[];
  documents?: BankDocument[];
  runKey?: number | null;
  onOpenDoc?: (documentId: string) => void;
}) {
  if (items.length === 0) return null;
  return (
    <div className="line">
      <small>{name}</small>
      {[...new Set(items)].map((item) =>
        onOpenDoc && findDocument(documents, item, runKey) ? (
          <button key={item} type="button" className="rule-chip-btn" onClick={() => onOpenDoc(item)}>
            {`${item} · Read`}
          </button>
        ) : (
          <span key={item} className="reference" title={onOpenDoc ? "Partner bank rule" : undefined}>
            {item}
          </span>
        ),
      )}
    </div>
  );
}

interface CorrectionFormProps {
  caseKey: number;
  step: Step;
  onSaved: () => Promise<void>;
  onClose: () => void;
}

function CorrectionForm({ caseKey, step, onSaved, onClose }: CorrectionFormProps) {
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const verdicts = otherVerdicts(step);

  async function save(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      await post(`/cases/${caseKey}/steps/${step.step_key}/corrections`, {
        why: form.get("why"),
        should_be: form.get("should_be"),
      });
      await onSaved();
      onClose();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setProblem(error.message);
      setBusy(false);
    }
  }

  return (
    <form className="panel outlined" onSubmit={save}>
      <h3>What was wrong with this decision?</h3>
      <label>
        Your reason
        <textarea name="why" rows={3} required maxLength={2000} autoFocus />
      </label>
      {verdicts.length > 0 ? (
        <fieldset>
          <legend>Who really owns this account?</legend>
          {verdicts.map((verdict) => (
            <label key={verdict} className="choice">
              <input type="radio" name="should_be" value={verdict} required defaultChecked={verdicts.length === 1} />
              {OWNERS[verdict].charAt(0).toUpperCase() + OWNERS[verdict].slice(1)}
            </label>
          ))}
          <p className="soft">It counts as one sign when a later case has a similar account.</p>
        </fieldset>
      ) : (
        <p className="soft">
          We save this for your bank. To change later decisions, correct the step that checked the account.
        </p>
      )}
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      <div className="line">
        <button className="primary" disabled={busy}>
          Save correction
        </button>
        <button type="button" onClick={onClose}>
          Cancel
        </button>
      </div>
    </form>
  );
}
