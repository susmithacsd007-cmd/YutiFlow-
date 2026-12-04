import { CircleCheck, Clock3, TriangleAlert, X } from "lucide-react";
import type { ReactNode } from "react";

export type StatusTone = "critical" | "warning" | "safe" | "pending";

const icons = { critical: X, warning: TriangleAlert, safe: CircleCheck, pending: Clock3 };

export function StatusIndicator({ tone, children }: { tone: StatusTone; children: ReactNode }) {
  const Icon = icons[tone];
  return <span className={`status-indicator status-indicator--${tone}`}>
    <span className="status-led" aria-hidden="true" />
    <span className="status-label">{children}</span>
    <Icon size={17} strokeWidth={2.3} aria-hidden="true" />
  </span>;
}
