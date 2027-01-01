import { useState } from "react";
import type { BankDocument } from "../api";
import { Chip } from "../Chip";
import { ListNote } from "../ListNote";
import { useLoaded } from "../useLoaded";
import { day, useBankNames } from "../words";

const keyOf = (document: BankDocument) => `${document.document_id} ${document.run_id ?? ""}`;

export function Documents({ path = "/documents" }: { path?: string } = {}) {
  const documents = useLoaded<BankDocument[]>(path);
  const [search, setSearch] = useState("");
  const [chosen, setChosen] = useState<string>();

  const words = search.toLowerCase().split(/\s+/);
  const found = (documents.data ?? []).filter((document) => {
    const text = `${document.document_id} ${document.title} ${document.body}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
  const open = found.find((document) => keyOf(document) === chosen) ?? found[0];

  return (
    <>
      <header className="stack tight">
        <h1>Documents</h1>
        <p className="soft">The rules we follow for every freeze. You can read them here, but not change them.</p>
      </header>
      <ListNote list={documents} empty="No documents have been loaded yet." />
      {documents.data && documents.data.length > 0 && (
        <div className="columns reading">
          <section className="card stack">
            <label>
              Search
              <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} />
            </label>
            {found.length === 0 && <p>No document has these words.</p>}
            <ul className="document-list">
              {found.map((document) => (
                <li key={keyOf(document)}>
                  <button aria-current={document === open || undefined} onClick={() => setChosen(keyOf(document))}>
                    <span>{document.document_id}</span>
                    <span>{document.title}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
          {open && <Reader document={open} />}
        </div>
      )}
    </>
  );
}

/** The documents use Markdown for headings and bold text. */
function withoutMarks(text: string): string {
  return text.replace(/^#+ /gm, "").replaceAll("**", "");
}

function Reader({ document }: { document: BankDocument }) {
  const names = useBankNames();
  return (
    <article className="panel outlined">
      <div className="line">
        <h1 className="grow">{document.document_id}</h1>
        {document.run_id && <Chip tone="unsure">{`Only in run ${document.run_id}`}</Chip>}
      </div>
      <h3>{document.title}</h3>
      <p className="soft">
        From {names[document.issuer] ?? document.issuer}. Applies from {day(document.effective)}
        {document.replaces && `, and replaces ${document.replaces}`}.
      </p>
      <pre className="document-text">{withoutMarks(document.body)}</pre>
    </article>
  );
}
