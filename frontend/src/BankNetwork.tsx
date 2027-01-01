import type { RunNetwork } from "./api";
import { Chip } from "./Chip";
import { clock, count, sentence, taka, useBankNames } from "./words";

interface BankNetworkProps {
  networks?: RunNetwork[];
  selectedRunKey?: number;
  ownBank?: string | null;
}

export function BankNetwork({ networks, selectedRunKey, ownBank }: BankNetworkProps) {
  const names = useBankNames();
  if (!networks || networks.length === 0) return null;

  const active = networks.find((item) => item.run_key === selectedRunKey) ?? networks[0];
  if (!active) return null;

  const connectedCount = active.banks.filter((b) => b.connected).length;
  const ownState = ownBank ? active.banks.find((b) => b.bank === ownBank) : undefined;
  const runTone = active.status === "RUNNING" ? "working" : active.status === "ENDED" ? "good" : "unsure";

  return (
    <section className="card stack" aria-label="Multi-bank network connectivity">
      <div className="toolbar">
        <div className="stack tight">
          <div className="line">
            <h2>Multi-bank network</h2>
            <Chip tone={runTone}>{`Run ${active.run_id} · ${sentence(active.status)}`}</Chip>
          </div>
          <p className="soft">
            {`${connectedCount} of ${active.banks.length} banks connected via Golden Hour API. `}
            Connected banks share full cross-bank transaction records; unconnected banks share basic facts and still
            accept freeze requests.
          </p>
        </div>
        {ownState && (
          <Chip tone={ownState.connected ? "good" : "unsure"}>
            {ownState.connected ? `${ownState.name}: Connected` : `${ownState.name}: Basic access only`}
          </Chip>
        )}
      </div>

      <ul className="network-grid" aria-label="Connected banks in this run">
        {active.banks.map((bank) => {
          const isOwn = ownBank === bank.bank;
          return (
            <li
              key={bank.bank}
              className={`network-node ${bank.connected ? "is-connected" : "is-basic"} ${isOwn ? "is-own" : ""}`}
            >
              <div className="node-top">
                <span className={`live-dot ${bank.connected ? "on" : ""}`} aria-hidden="true" />
                <strong className="grow">{bank.name}</strong>
                {isOwn && <span className="own-tag">You</span>}
              </div>
              <span className="node-state">
                {bank.connected ? "API connected · Full records" : bank.joining ? "Connecting…" : "Not connected · Basic only"}
              </span>
              <small>
                {bank.connected && bank.connected_at
                  ? `Handshake at ${clock(bank.connected_at)}`
                  : "Still accepts freeze requests"}
              </small>
            </li>
          );
        })}
      </ul>

      <div className="stack tight">
        <div className="line">
          <h3>Cross-bank collaboration</h3>
          <small>
            {active.links.length > 0
              ? count(active.links.length, "active inter-bank corridor")
              : "No cross-bank corridors in this run yet"}
          </small>
        </div>

        {active.links.length === 0 ? (
          <p className="soft">
            {ownBank
              ? "No stolen funds have crossed between your bank and another bank in this run yet."
              : "All cases in this run stayed within a single bank so far."}
          </p>
        ) : (
          <ul className="corridor-list">
            {active.links.map((link) => {
              const fromName = names[link.from_bank] ?? link.from_bank;
              const toName = names[link.to_bank] ?? link.to_bank;
              const direction = ownBank
                ? link.from_bank === ownBank
                  ? "Outbound · your customer"
                  : "Inbound · freeze at your bank"
                : null;
              return (
                <li key={`${link.from_bank}-${link.to_bank}`} className="corridor-row">
                  <div className="corridor-path">
                    <strong className={ownBank === link.from_bank ? "corridor-own" : undefined}>{fromName}</strong>
                    <span className="corridor-arrow" aria-hidden="true">
                      ──▶
                    </span>
                    <strong className={ownBank === link.to_bank ? "corridor-own" : undefined}>{toName}</strong>
                  </div>
                  <div className="line">
                    {direction && <Chip tone={link.from_bank === ownBank ? "working" : "frozen"}>{direction}</Chip>}
                    {link.frozen_amount > 0 && <Chip tone="good">{`${taka(link.frozen_amount)} frozen`}</Chip>}
                    {link.moved_amount > 0 && <span className="reference">{`${taka(link.moved_amount)} traced`}</span>}
                    <small>{count(link.cases, "case")}</small>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {ownBank && (
          <small>
            Privacy enforced: your bank sees only cross-bank corridors involving your institution, never another bank's
            account numbers or victim identity.
          </small>
        )}
      </div>
    </section>
  );
}
