import { clockSeconds } from "./words";

interface LiveBadgeProps {
  updatedAt?: Date;
  onRefresh: () => void;
}

export function LiveBadge({ updatedAt, onRefresh }: LiveBadgeProps) {
  return (
    <div className="live-status" role="status" aria-live="polite">
      <span className={updatedAt ? "live-dot on" : "live-dot"} aria-hidden="true" />
      <span>{updatedAt ? `Live · ${clockSeconds(updatedAt)}` : "Connecting…"}</span>
      <button type="button" className="compact" onClick={onRefresh}>
        Refresh
      </button>
    </div>
  );
}
