import { useEffect } from "react";
import type { BankDocument } from "./api";
import { Chip } from "./Chip";
import { day, useBankNames } from "./words";

/** Pick the exact run-scoped rule change if one exists for `runKey`, else the base document (`run_key === null`). */
export function findDocument(
  documents: BankDocument[],
  documentId: string,
  runKey?: number | null,
): BankDocument | undefined {
  if (runKey != null) {
    const forRun = documents.find((item) => item.document_id === documentId && item.run_key === runKey);
    if (forRun) return forRun;
  }
  const base = documents.find((item) => item.document_id === documentId && item.run_key === null);
  return base ?? (runKey == null ? documents.find((item) => item.document_id === documentId) : undefined);
}

interface DocumentModalProps {
  documentId: string | null;
  runKey?: number | null;
  documents: BankDocument[];
  onClose: () => void;
}

function withoutMarks(text: string): string {
  return text.replace(/^#+ /gm, "").replaceAll("**", "");
}

export function DocumentModal({ documentId, runKey, documents, onClose }: DocumentModalProps) {
  const names = useBankNames();

  useEffect(() => {
    if (!documentId) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [documentId, onClose]);

  if (!documentId) return null;

  const doc = findDocument(documents, documentId, runKey);

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`Document ${documentId}`}
      onClick={onClose}
    >
      <article className="modal-sheet" onClick={(event) => event.stopPropagation()}>
        <header className="modal-head">
          <div className="stack tight">
            <div className="line">
              <h2>{documentId}</h2>
              {doc?.run_id && <Chip tone="unsure">{`Updated in run ${doc.run_id}`}</Chip>}
            </div>
            {doc && <p className="modal-title">{doc.title}</p>}
          </div>
          <button type="button" className="compact" onClick={onClose} aria-label="Close document">
            Close
          </button>
        </header>
        {doc ? (
          <div className="modal-body stack">
            <p className="soft">
              Issued by <strong>{names[doc.issuer] ?? doc.issuer}</strong> · Effective {day(doc.effective)}
              {doc.replaces ? ` · Replaces ${doc.replaces}` : ""}
            </p>
            <pre className="document-text">{withoutMarks(doc.body)}</pre>
          </div>
        ) : (
          <div className="modal-body">
            <p className="soft">
              Document <strong>{documentId}</strong> belongs to a partner bank or has not been loaded yet.
            </p>
          </div>
        )}
      </article>
    </div>
  );
}
