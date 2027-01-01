import type { Money } from "./api";
import { taka } from "./words";

const PARTS = [
  ["frozen", "Frozen", "frozen-money"],
  ["for_now", "Frozen for now", "for-now-money"],
  ["loose", "Not frozen", "loose-money"],
  ["cash", "Taken as cash", "cash-money"],
] as const;

/** One bar for all stolen money, split by where it is now. A large one names its parts. */
export function MoneyBar({ money, large }: { money: Money; large?: boolean }) {
  const parts = PARTS.filter(([part]) => money[part] > 0);
  const inWords = parts.map(([part, name]) => `${name}: ${taka(money[part])}`).join(", ");
  return (
    <div className={large ? "money-bar large" : "money-bar"} role="img" aria-label={inWords}>
      {parts.map(([part, name, look]) => (
        <div key={part} className={look} style={{ flex: `${money[part]} 1 0` }} title={`${name}: ${taka(money[part])}`}>
          {large && (
            <>
              <strong>{taka(money[part])}</strong>
              {name}
            </>
          )}
        </div>
      ))}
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

/** The headline of a page: how much is frozen, in one sentence and one bar. */
export function MoneyHeadline({ money }: { money: Money }) {
  if (money.stolen === 0) return <h1 className="number">No stolen money reported</h1>;
  return (
    <>
      <h1 className="number">
        {money.frozen.toLocaleString("en-US")} of {taka(money.stolen)} is frozen
      </h1>
      <MoneyBar money={money} large />
    </>
  );
}
