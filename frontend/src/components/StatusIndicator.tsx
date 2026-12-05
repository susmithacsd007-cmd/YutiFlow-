import { CircleCheck, Clock3, TriangleAlert, CircleAlert, type LucideIcon } from "lucide-react";
import { useLanguage } from "./Language";
import type { ReactNode } from "react";

export type StatusTone = "critical" | "warning" | "safe" | "pending";

const icons = { critical: CircleAlert, warning: TriangleAlert, safe: CircleCheck, pending: Clock3 };

export function StatusIndicator({ tone, children, icon }: { tone: StatusTone; children: ReactNode; icon?: LucideIcon }) {
  const { t } = useLanguage();
  const Icon = icon ?? icons[tone];
  return <span className={`status-indicator status-indicator--${tone}`}>
    <span className="status-label">{typeof children === "string" ? t(children) : children}</span>
    <Icon size={17} strokeWidth={2.3} aria-hidden="true" />
  </span>;
}
