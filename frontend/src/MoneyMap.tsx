import type { Stop, Trail } from "./api";
import { clock, taka, useBankNames } from "./words";

const WIDTH = 248;
const HEIGHT = 112;
const GAP_X = 148;
const GAP_Y = 28;
const PAD_Y = 18;

interface MoneyMapProps {
  trail: Trail;
  stolen: number;
  isTheft: boolean;
}

/** Draws the stolen money from account to account. A thicker line carries more money, with transfer labels on each edge. */
export function MoneyMap({ trail, stolen, isTheft }: MoneyMapProps) {
  const names = useBankNames();
  const stops = arrange(trail);
  const width = Math.max(...stops.map((stop) => stop.x)) + WIDTH;
  const height = Math.max(...stops.map((stop) => stop.y)) + HEIGHT + PAD_Y;

  const base = Math.max(stolen, 1);

  return (
    <div className="map-scroll" tabIndex={0} role="region" aria-label="Money trail">
      <div className="money-map" style={{ width, height }}>
        <svg width={width} height={height} aria-hidden="true">
          {trail.flows.map((flow, index) => {
            const [from, to] = [stops[flow.source], stops[flow.target]];
            if (!from || !to) return null;
            const [x1, y1, x2, y2] = [from.x + WIDTH, from.y + HEIGHT / 2, to.x, to.y + HEIGHT / 2];
            const middle = (x1 + x2) / 2;
            const strokeWidth = Math.max(3, Math.min(20, (20 * flow.amount) / base));
            const label =
              to.bank === "CASH"
                ? taka(flow.amount)
                : `${flow.amount.toLocaleString("en-US")} Tk · ${clock(flow.at)}`;
            const labelWidth = Math.max(76, label.length * 7.2 + 16);
            const labelY = (y1 + y2) / 2 - (y1 === y2 ? strokeWidth / 2 + 16 : 0);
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
                  x={middle - labelWidth / 2}
                  y={labelY - 12}
                  width={labelWidth}
                  height={24}
                  rx={12}
                  fill="var(--page)"
                  stroke="var(--line-strong)"
                  strokeWidth={1.5}
                />
                <text
                  x={middle}
                  y={labelY + 4}
                  textAnchor="middle"
                  fontSize="12"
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

/** Puts each account one column after the account that first paid it, and centres every column. */
function arrange(trail: Trail): (Stop & { x: number; y: number })[] {
  const column: number[] = trail.stops.map(() => 0);
  const seen = new Set<number>();
  for (const { source, target } of trail.flows) {
    seen.add(source);
    if (!seen.has(target)) column[target] = (column[source] ?? 0) + 1;
    seen.add(target);
  }
  const size = (wanted: number) => column.filter((c) => c === wanted).length;
  const tallest = Math.max(...column.map(size));
  return trail.stops.map((stop, index) => {
    const c = column[index] ?? 0;
    const row = column.slice(0, index).filter((earlier) => earlier === c).length;
    return { ...stop, x: c * (WIDTH + GAP_X), y: PAD_Y + (row + (tallest - size(c)) / 2) * (HEIGHT + GAP_Y) };
  });
}
