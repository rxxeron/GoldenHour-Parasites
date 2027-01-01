import { createContext, useContext, useEffect } from "react";
import type { CaseFile, Evidence } from "./api";
import { useLoaded } from "./useLoaded";
import { clock, plain, useBankNames } from "./words";

/** Which case's evidence can be opened here. An admin reads it through another route. */
export interface EvidenceSource {
  caseKey: number;
  isAdmin: boolean;
  /** Another bank's officer may see transfers, but not what the customer wrote or sent */
  isHome: boolean;
  open: (evidenceId: string) => void;
}

export const EvidenceContext = createContext<EvidenceSource | null>(null);

const pathOf = (source: EvidenceSource) => `${source.isAdmin ? "/admin" : ""}/cases/${source.caseKey}`;

export function labelEvidence(ref: string): string {
  if (/^TX-/i.test(ref)) return `Transfer ${ref}`;
  if (/^MSG-/i.test(ref)) return `Message ${ref}`;
  if (/^ST-/i.test(ref)) return `Caller statement ${ref}`;
  if (/^F-/i.test(ref)) return `File ${ref}`;
  if (/^AP-/i.test(ref)) return `Bank approval ${ref}`;
  if (/^FZ-/i.test(ref)) return `Freeze ${ref}`;
  if (/^(BC|DW|NB|OH|SK)-\d+$/i.test(ref)) return `Account ${ref}`;
  return ref;
}

/** A piece of evidence. It opens when there is something behind it that this person may see. */
export function EvidenceChip({ id }: { id: string }) {
  const source = useContext(EvidenceContext);
  const names = useBankNames();
  const label = labelEvidence(plain(id, names));
  if (source?.isHome && /^F-\d+$/.test(id)) {
    return (
      <a className="evidence-chip" href={`/api${pathOf(source)}/files/${id}`} target="_blank" rel="noopener">
        {label} ↗
      </a>
    );
  }
  if (source && (/^TX-\d+$/.test(id) || (source.isHome && /^ST-\d+$/.test(id)))) {
    return (
      <button type="button" className="rule-chip-btn" onClick={() => source.open(id)}>
        {label}
      </button>
    );
  }
  return <span className="reference">{label}</span>;
}

export function FileLink({ file }: { file: CaseFile }) {
  const source = useContext(EvidenceContext);
  const inside = (
    <>
      <span className="file-tag">{file.content_type.replace("application/", "").toUpperCase() || "FILE"}</span>
      <strong>{file.name}</strong>
    </>
  );
  if (!source?.isHome) return <span className="file-pill">{inside}</span>;
  return (
    <a className="file-pill" href={`/api${pathOf(source)}/files/${file.id}`} target="_blank" rel="noopener">
      {inside}
      <span className="doc-cta">Open ↗</span>
    </a>
  );
}

export function EvidenceModal({ evidenceId, onClose }: { evidenceId: string; onClose: () => void }) {
  const source = useContext(EvidenceContext);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  if (!source) return null;
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label={labelEvidence(evidenceId)} onClick={onClose}>
      <article className="modal-sheet" onClick={(event) => event.stopPropagation()}>
        <header className="modal-head">
          <h2>{labelEvidence(evidenceId)}</h2>
          <button type="button" className="compact" onClick={onClose} aria-label="Close evidence" autoFocus>
            Close
          </button>
        </header>
        <EvidenceBody path={`${pathOf(source)}/evidence/${evidenceId}`} />
      </article>
    </div>
  );
}

function EvidenceBody({ path }: { path: string }) {
  const { data: evidence, error } = useLoaded<Evidence>(path);
  return (
    <div className="modal-body stack">
      {error && (
        <p className="problem" role="alert">
          {error.message}
        </p>
      )}
      {!evidence && !error && <p>Loading…</p>}
      {evidence?.at && <p className="soft">{clock(evidence.at)} in the city</p>}
      {evidence && (
        <dl className="evidence-facts">
          {evidence.facts.map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
      {evidence?.text && <blockquote className="evidence-words">{evidence.text}</blockquote>}
      {evidence?.files.map((file) => <FileLink key={file.id} file={file} />)}
    </div>
  );
}
