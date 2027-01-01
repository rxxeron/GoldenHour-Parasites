import type { Stop, Trail } from "./api";
import { clock, taka, useBankNames } from "./words";

const WIDTH = 248;
const HEIGHT = 112;
const GAP_X = 160;
const GAP_Y = 32;
const PAD_Y = 22;

interface MoneyMapProps {
  trail: Trail;
  stolen: number;
  isTheft: boolean;
}

/** Draws the stolen money from account to account. A thicker line carries more money, with non-overlapping labels. */
export function MoneyMap({ trail, stolen, isTheft }: MoneyMapProps) {
  const names = useBankNames();
  const stops = arrange(trail);
  const width = Math.max(...stops.map((stop) => stop.x), 0) + WIDTH;
  const height = Math.max(...stops.map((stop) => stop.y), 0) + HEIGHT + PAD_Y;
  const base = Math.max(stolen, 1);

  // Track placed pill Y positions in each horizontal corridor so crossing curves don't overlap labels.
  const placedLabels: { x: number; y: number }[] = [];

  return (
    <div className="map-scroll" tabIndex={0} role="region" aria-label="Money trail">
      <div className="money-map" style={{ width, height }}>
        <svg width={width} height={height} aria-hidden="true">
          {trail.flows.map((flow, index) => {
            const [from, to] = [stops[flow.source], stops[flow.target]];
            if (!from || !to) return null;
            const forward = to.x >= from.x;
            const x1 = forward ? from.x + WIDTH : from.x;
            const y1 = from.y + HEIGHT / 2;
            const x2 = forward ? to.x : to.x + WIDTH;
            const y2 = to.y + HEIGHT / 2;
            const middle = (x1 + x2) / 2;
            const strokeWidth = Math.max(3, Math.min(20, (20 * flow.amount) / base));
            const label =
              to.bank === "CASH"
                ? taka(flow.amount)
                : `${flow.amount.toLocaleString("en-US")} Tk · ${clock(flow.at)}`;
            const labelWidth = Math.max(82, label.length * 7.8 + 18);

            // Evaluate cubic Bezier midpoint and nudge vertically if another label occupies that spot.
            const t = y1 === y2 ? 0.5 : 0.42;
            const u = 1 - t;
            const px = u * u * u * x1 + 3 * u * u * t * middle + 3 * u * t * t * middle + t * t * t * x2;
            let py =
              u * u * u * y1 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t * t * t * y2 - (y1 === y2 ? strokeWidth / 2 + 16 : 0);
            for (const other of placedLabels) {
              if (Math.abs(other.x - px) < labelWidth * 0.85 && Math.abs(other.y - py) < 28) {
                py = other.y + 30;
              }
            }
            placedLabels.push({ x: px, y: py });

            return (
              <g key={index} className="flow-edge">
                <path
                  d={`M${x1} ${y1}C${middle} ${y1} ${middle} ${y2} ${x2} ${y2}`}
                  fill="none"
                  stroke={to.bank === "CASH" ? "var(--ink)" : "var(--action)"}
                  strokeWidth={strokeWidth}
                  strokeOpacity={0.85}
                />
                <rect
                  x={px - labelWidth / 2}
                  y={py - 13}
                  width={labelWidth}
                  height={26}
                  rx={13}
                  fill="var(--page)"
                  stroke="var(--line-strong)"
                  strokeWidth={1.5}
                />
                <text
                  x={px}
                  y={py + 4}
                  textAnchor="middle"
                  fontSize="13"
                  fontWeight="700"
                  fill="var(--ink)"
                >
                  {label}
                </text>
              </g>
            );
          })}
        </svg>
        <ol>
          {stops.map((stop, index) => {
            const arrival = trail.flows.find((flow) => flow.target === index);
            const isCash = stop.bank === "CASH";
            return (
              <li
                key={index}
                className={`stop ${look(stop)}`}
                style={{ left: stop.x, top: stop.y, width: WIDTH, height: HEIGHT }}
              >
                <strong>{isCash ? "Cash" : (names[stop.bank] ?? stop.bank)}</strong>
                <span>
                  {!isCash && (stop.account_id ?? "One account")}
                  {arrival && `${isCash ? "Taken out" : " ·"} ${clock(arrival.at)}`}
                </span>
                <strong>{whatHappened(stop, trail, index, isTheft)}</strong>
              </li>
            );
          })}
        </ol>
      </div>
    </div>
  );
}

function look(stop: Stop): string {
  if (stop.bank === "CASH") return "cash-money";
  if (stop.frozen > 0) return "frozen-money";
  return stop.for_now > 0 ? "for-now-money" : "";
}

function whatHappened(stop: Stop, trail: Trail, index: number, isTheft: boolean): string {
  if (stop.bank === "CASH") return `${taka(stop.received)} gone`;
  if (stop.frozen > 0) return `${taka(stop.frozen)} frozen`;
  if (stop.for_now > 0) return `${taka(stop.for_now)} for now`;
  const left = trail.flows.filter((flow) => flow.source === index).reduce((sum, flow) => sum + flow.amount, 0);
  if (stop.received === 0) return `${taka(left)} ${isTheft ? "stolen" : "paid"}`;
  if (left > 0) return `${taka(left)} sent on`;
  return stop.verdict === "HONEST" ? "Looks honest" : `${taka(stop.received)} arrived`;
}

/** Longest-path relaxation (bounded to stop cycles) puts every downstream account to the right of its sources. */
function arrange(trail: Trail): (Stop & { x: number; y: number })[] {
  const n = trail.stops.length;
  const column: number[] = trail.stops.map(() => 0);
  for (let pass = 0; pass < n; pass++) {
    let changed = false;
    for (const { source, target } of trail.flows) {
      if (source === target) continue;
      const next = (column[source] ?? 0) + 1;
      if (next > (column[target] ?? 0) && next < n) {
        column[target] = next;
        changed = true;
      }
    }
    if (!changed) break;
  }
  const size = (wanted: number) => column.filter((c) => c === wanted).length;
  const tallest = Math.max(...column.map(size), 1);
  return trail.stops.map((stop, index) => {
    const c = column[index] ?? 0;
    const row = column.slice(0, index).filter((earlier) => earlier === c).length;
    return { ...stop, x: c * (WIDTH + GAP_X), y: PAD_Y + (row + (tallest - size(c)) / 2) * (HEIGHT + GAP_Y) };
  });
}
