import type { Freeze, Movement } from "./api";

interface Props {
  movements: Movement[];
  freezes: Freeze[];
  homeBank: string;
}

interface NodeLayout {
  id: string;
  bank: string;
  verdict: Movement["verdict"] | "ORIGIN" | "CASH";
  frozen: number;
  col: number;
  x: number;
  y: number;
}

const NODE_W = 168;
const NODE_H = 62;
const COL_GAP = 104;
const ROW_GAP = 26;
const PAD = 20;

function money(amount: number): string {
  return `${amount.toLocaleString()} Tk`;
}

function buildLayout(movements: Movement[], freezes: Freeze[], homeBank: string) {
  const frozenByAccount = new Map<string, number>();
  for (const freeze of freezes) {
    if (freeze.status === "ACTIVE" || freeze.status === "UNDER_REVIEW") {
      frozenByAccount.set(freeze.account_id, (frozenByAccount.get(freeze.account_id) ?? 0) + freeze.amount);
    }
  }

  const incoming = new Set<string>();
  const bankOf = new Map<string, string>();
  const verdictOf = new Map<string, NodeLayout["verdict"]>();
  const edgesBySource = new Map<string, string[]>();

  for (const move of movements) {
    incoming.add(move.to_account);
    if (!bankOf.has(move.from_account)) bankOf.set(move.from_account, homeBank);
    bankOf.set(move.to_account, move.to_bank);
    if (move.to_account === "CASH") {
      verdictOf.set("CASH", "CASH");
    } else if (move.verdict) {
      verdictOf.set(move.to_account, move.verdict);
    }
    const next = edgesBySource.get(move.from_account) ?? [];
    if (!next.includes(move.to_account)) next.push(move.to_account);
    edgesBySource.set(move.from_account, next);
  }

  const allIds = [...bankOf.keys()];
  const roots = allIds.filter((id) => !incoming.has(id));
  const depth = new Map<string, number>();
  const queue: string[] = roots.length > 0 ? [...roots] : allIds.slice(0, 1);
  for (const root of queue) {
    depth.set(root, 0);
    if (!verdictOf.has(root)) verdictOf.set(root, "ORIGIN");
  }

  while (queue.length > 0) {
    const current = queue.shift()!;
    const nextDepth = (depth.get(current) ?? 0) + 1;
    for (const target of edgesBySource.get(current) ?? []) {
      const prev = depth.get(target);
      if (prev === undefined || (nextDepth > prev && nextDepth <= allIds.length)) {
        depth.set(target, nextDepth);
        queue.push(target);
      }
    }
  }

  for (const id of allIds) {
    if (!depth.has(id)) depth.set(id, 0);
  }

  const maxNonCash = Math.max(
    0,
    ...allIds.filter((id) => id !== "CASH").map((id) => depth.get(id) ?? 0),
  );
  if (depth.has("CASH")) depth.set("CASH", Math.max(depth.get("CASH") ?? 1, maxNonCash));

  const columns = new Map<number, string[]>();
  for (const id of allIds) {
    const col = depth.get(id) ?? 0;
    const list = columns.get(col) ?? [];
    list.push(id);
    columns.set(col, list);
  }

  const colCount = Math.max(...columns.keys()) + 1;
  const maxRows = Math.max(...[...columns.values()].map((list) => list.length));
  const width = PAD * 2 + colCount * NODE_W + Math.max(0, colCount - 1) * COL_GAP;
  const height = PAD * 2 + maxRows * NODE_H + Math.max(0, maxRows - 1) * ROW_GAP;

  const nodes = new Map<string, NodeLayout>();
  for (const [col, ids] of columns) {
    const colHeight = ids.length * NODE_H + Math.max(0, ids.length - 1) * ROW_GAP;
    const startY = (height - colHeight) / 2;
    ids.forEach((id, index) => {
      nodes.set(id, {
        id,
        bank: bankOf.get(id) ?? "",
        verdict: verdictOf.get(id) ?? null,
        frozen: frozenByAccount.get(id) ?? 0,
        col,
        x: PAD + col * (NODE_W + COL_GAP),
        y: startY + index * (NODE_H + ROW_GAP),
      });
    });
  }

  return { nodes, width, height };
}

export function MoneyMap({ movements, freezes, homeBank }: Props) {
  if (movements.length === 0) {
    return <p>No stolen money movements recorded for this case yet.</p>;
  }

  const { nodes, width, height } = buildLayout(movements, freezes, homeBank);

  // Aggregate parallel transfers between the same pair of accounts for cleaner arrows.
  const links = new Map<string, { from: string; to: string; amount: number; count: number }>();
  for (const move of movements) {
    const key = `${move.from_account}->${move.to_account}`;
    const existing = links.get(key);
    if (existing) {
      existing.amount += move.amount;
      existing.count += 1;
    } else {
      links.set(key, { from: move.from_account, to: move.to_account, amount: move.amount, count: 1 });
    }
  }

  return (
    <div className="stack">
      <div className="map-wrap">
        <svg
          className="money-map"
          viewBox={`0 0 ${width} ${height}`}
          width={width}
          height={height}
          role="img"
          aria-label="Stolen money flow diagram"
        >
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#5a6478" />
            </marker>
          </defs>
          {[...links.values()].map((link) => {
            const src = nodes.get(link.from);
            const dst = nodes.get(link.to);
            if (!src || !dst) return null;
            const x1 = src.x + NODE_W;
            const y1 = src.y + NODE_H / 2;
            const x2 = dst.x;
            const y2 = dst.y + NODE_H / 2;
            const curve = Math.max(36, Math.abs(x2 - x1) * 0.45);
            const midX = (x1 + x2) / 2;
            const midY = (y1 + y2) / 2 - 8;
            return (
              <g key={`${link.from}->${link.to}`}>
                <path
                  d={`M ${x1} ${y1} C ${x1 + curve} ${y1}, ${x2 - curve} ${y2}, ${x2} ${y2}`}
                  fill="none"
                  stroke="#5a6478"
                  strokeWidth="2"
                  markerEnd="url(#arrow)"
                />
                <text x={midX} y={midY} textAnchor="middle" className="edge-label">
                  {money(link.amount)}
                  {link.count > 1 ? ` (${link.count}×)` : ""}
                </text>
              </g>
            );
          })}
          {[...nodes.values()].map((node) => (
            <g key={node.id} className={`map-node ${node.verdict ?? "UNKNOWN"}`}>
              <rect x={node.x} y={node.y} width={NODE_W} height={NODE_H} rx="8" />
              <text x={node.x + 10} y={node.y + 21} className="node-title">
                {node.id}
              </text>
              <text x={node.x + 10} y={node.y + 38} className="node-sub">
                {node.id === "CASH"
                  ? `Cash out (${node.bank})`
                  : `${node.bank}${node.verdict && node.verdict !== "ORIGIN" ? ` · ${node.verdict}` : ""}`}
              </text>
              {node.frozen > 0 && (
                <text x={node.x + 10} y={node.y + 53} className="node-frozen">
                  Frozen: {money(node.frozen)}
                </text>
              )}
            </g>
          ))}
        </svg>
      </div>

      <ul className="rows">
        {movements.map((move) => (
          <li key={move.ref}>
            <div className="grow">
              <div className="inline-meta">
                <strong>{move.from_account}</strong>
                <span>→</span>
                <strong>{move.to_account}</strong>
                <small>({move.to_bank})</small>
                <strong>{money(move.amount)}</strong>
                {move.verdict && (
                  <span
                    className={`tag ${move.verdict === "CRIMINAL" ? "URGENT" : move.verdict === "UNSURE" ? "UNSURE" : ""}`}
                  >
                    {move.verdict}
                  </span>
                )}
              </div>
              <p>Transfer {move.ref}</p>
            </div>
            <time dateTime={move.at}>{new Date(move.at).toLocaleString()}</time>
          </li>
        ))}
      </ul>
    </div>
  );
}
