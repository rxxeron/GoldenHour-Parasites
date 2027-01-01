import type { Tone } from "./words";

export function Chip({ tone = "plain", children }: { tone?: Tone; children: string }) {
  return <span className={`chip ${tone}`}>{children}</span>;
}
