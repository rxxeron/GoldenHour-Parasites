import { type SyntheticEvent, useState } from "react";
import { ApiError, post, type Step } from "../api";
import { Chip } from "../Chip";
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
}

/** One thing we did, with its time, result, reason, documents, evidence and doubt. */
export function StepRow({ caseKey, step, onCorrected }: StepRowProps) {
  const names = useBankNames();
  const [isCorrecting, setIsCorrecting] = useState(false);
  const verdict = VERDICTS.find(([start]) => step.result?.startsWith(start));
  const details = verdict
    ? step.result
        ?.slice(verdict[0].length)
        .replace(/^[:\s]+/, "")
        .replace(/^\(score (-?\d+)\)$/, "Score $1. We freeze from 3.")
    : step.result;

  return (
    <li className="step">
      <time dateTime={step.at}>{clock(step.at)}</time>
      <div className="stack tight">
        <div className="line">
          <h3>{plain(step.summary, names)}</h3>
          {verdict && <Chip tone={verdict[2]}>{verdict[1]}</Chip>}
        </div>
        {details && <p>{capital(plain(details, names))}</p>}
        {step.reason && <p>{capital(plain(step.reason, names))}.</p>}
        <References name="Bank rule" items={step.documents} />
        <References name="Evidence" items={step.evidence} />
        {step.unsure && <p className="doubt">Unsure: {plain(step.unsure, names)}</p>}
        {step.corrections.map((correction) => (
          <div key={correction.correction_key} className="panel blue">
            <strong>{correction.written_by} marked this as wrong</strong>
            <p>{correction.why}</p>
          </div>
        ))}
        {isCorrecting ? (
          <CorrectionForm caseKey={caseKey} step={step} onSaved={onCorrected} onClose={() => setIsCorrecting(false)} />
        ) : (
          CAN_BE_WRONG.has(step.kind) && (
            <div>
              <button onClick={() => setIsCorrecting(true)}>This was wrong</button>
            </div>
          )
        )}
      </div>
    </li>
  );
}

function References({ name, items }: { name: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="line">
      <small>{name}</small>
      {[...new Set(items)].map((item) => (
        <span key={item} className="reference">
          {item}
        </span>
      ))}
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

  async function save(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const why = new FormData(event.currentTarget).get("why");
    setBusy(true);
    try {
      await post(`/cases/${caseKey}/steps/${step.step_key}/corrections`, { why });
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
