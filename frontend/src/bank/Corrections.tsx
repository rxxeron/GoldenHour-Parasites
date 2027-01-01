import type { CorrectionSummary } from "../api";
import { ListNote } from "../ListNote";
import { useLoaded } from "../useLoaded";
import { clock, count, day, plain, useBankNames } from "../words";

export function Corrections() {
  const corrections = useLoaded<CorrectionSummary[]>("/corrections");
  const names = useBankNames();
  return (
    <>
      <header className="stack tight">
        <h1>Corrections</h1>
        <p className="soft">Decisions that your bank's officers marked as wrong, and why.</p>
      </header>
      <ListNote list={corrections} empty="Nobody has marked a decision as wrong. You can do that on a case's page." />
      {corrections.data && corrections.data.length > 0 && (
        <section className="card stack tight">
          <ul className="rows">
            {corrections.data.map((item) => (
              <li key={item.correction_key} className="stack tight">
                <h3>{item.why}</h3>
                <p>
                  <a href={`#/cases/${item.case_key}`}>
                    {item.case_id} in run {item.run_id}
                  </a>
                  : {plain(item.step_summary, names)}
                </p>
                {item.used_in.length > 0 && (
                  <p>
                    Counted in {count(item.used_in.length, "later case")}:{" "}
                    {(item.used_in_cases && item.used_in_cases.length > 0
                      ? item.used_in_cases
                      : item.used_in.map((caseKey, index) => ({
                          case_key: caseKey,
                          case_id: `Case #${index + 1}`,
                          run_id: "",
                        }))
                    ).map((used, index) => (
                      <span key={used.case_key}>
                        {index > 0 && ", "}
                        <a href={`#/cases/${used.case_key}`}>
                          {used.run_id ? `${used.case_id} (${used.run_id})` : used.case_id}
                        </a>
                      </span>
                    ))}
                  </p>
                )}
                <small>
                  {item.written_by}, {day(item.written_at)} at {clock(item.written_at)}
                </small>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
