import type { Money } from "./api";
import { Chip } from "./Chip";
import { percent, taka } from "./words";

const PARTS = [
  ["frozen", "Frozen", "frozen-money"],
  ["for_now", "Frozen for now", "for-now-money"],
  ["loose", "Still moving", "loose-money"],
  ["cash", "Taken as cash", "cash-money"],
] as const;

/** One bar for all stolen money, split by where it is now. A large one names its parts and shows the full legend. */
export function MoneyBar({ money, large }: { money: Money; large?: boolean }) {
  const parts = PARTS.filter(([part]) => money[part] > 0);
  const inWords = parts.map(([part, name]) => `${name}: ${taka(money[part])}`).join(", ");
  return (
    <div className={large ? "money-bar-wrap" : undefined}>
      <div className={large ? "money-bar large" : "money-bar"} role="img" aria-label={inWords || "No stolen money"}>
        {parts.map(([part, name, look]) => (
          <div
            key={part}
            className={look}
            style={{ flex: `${money[part]} 1 0` }}
            title={`${name}: ${taka(money[part])} (${percent(money[part], money.stolen)})`}
          >
            {large && (
              <>
                <strong>{taka(money[part])}</strong>
                <span>
                  {name} · {percent(money[part], money.stolen)}
                </span>
              </>
            )}
          </div>
        ))}
      </div>
      {large && (
        <ul className="money-legend" aria-label="Breakdown of stolen money">
          {PARTS.map(([part, name, look]) => {
            const amount = money[part];
            return (
              <li key={part} className={amount === 0 ? "empty" : undefined}>
                <span className={`swatch ${look}`} aria-hidden="true" />
                <span className="legend-name">{name}</span>
                <strong>{taka(amount)}</strong>
                <span className="soft">({percent(amount, money.stolen)})</span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function addUp(all: Money[]): Money {
  const total = { stolen: 0, frozen: 0, for_now: 0, loose: 0, cash: 0 };
  for (const money of all) {
    for (const part of Object.keys(total) as (keyof Money)[]) total[part] += money[part];
  }
  return total;
}

/** The headline of a page: how much is frozen, in one sentence, recovery badge, and segmented bar with legend. */
export function MoneyHeadline({ money }: { money: Money }) {
  if (money.stolen === 0) return <h1 className="number">No stolen money reported</h1>;
  const share = percent(money.frozen, money.stolen);
  const tone =
    money.frozen >= money.stolen
      ? "good"
      : money.frozen + money.for_now > 0
        ? "working"
        : money.cash >= money.stolen
          ? "plain"
          : "urgent";
  return (
    <div className="money-hero">
      <div className="line">
        <h1 className="number grow">
          {money.frozen.toLocaleString("en-US")} of {taka(money.stolen)} is frozen
        </h1>
        <Chip tone={tone}>{`${share} recovered`}</Chip>
      </div>
      <MoneyBar money={money} large />
    </div>
  );
}
