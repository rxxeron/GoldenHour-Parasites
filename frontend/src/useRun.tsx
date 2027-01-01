import { useState } from "react";

interface OfRun {
  run_key: number;
  run_id: string;
}

/** Keeps runs apart: starts on the newest one, and offers the others. The city's run ids repeat, so we use our key. */
export function useRun<T extends OfRun>(rows: T[] = []) {
  const [chosen, setChosen] = useState<number>();
  const runs = [...new Map(rows.map((row) => [row.run_key, row.run_id]))].sort(([a], [b]) => b - a);
  const current = runs.some(([key]) => key === chosen) ? chosen : runs[0]?.[0];
  const selectedRunId = runs.find(([key]) => key === current)?.[1];
  const picker = runs.length > 1 && (
    <label className="run-picker">
      <span>Run</span>
      <select className="run" value={current} onChange={(event) => setChosen(Number(event.target.value))}>
        {runs.map(([key, id], index) => (
          <option key={key} value={key}>
            {id}
            {index === 0 ? " (newest)" : ""}
          </option>
        ))}
      </select>
    </label>
  );
  return { rows: rows.filter((row) => row.run_key === current), picker, selectedRunId, selectedRunKey: current };
}
