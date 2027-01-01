import { clockSeconds } from "./words";

interface LiveBadgeProps {
  updatedAt?: Date;
  error?: string;
  onRefresh: () => void;
}

export function LiveBadge({ updatedAt, error, onRefresh }: LiveBadgeProps) {
  const dotClass = error ? "live-dot err" : updatedAt ? "live-dot on" : "live-dot";
  const text = error ? "Update issue" : updatedAt ? `Live · ${clockSeconds(updatedAt)}` : "Connecting…";
  return (
    <div className="live-status" role="status" aria-live="polite" title={error}>
      <span className={dotClass} aria-hidden="true" />
      <span>{text}</span>
      <button type="button" className="compact" onClick={onRefresh}>
        Refresh
      </button>
    </div>
  );
}
