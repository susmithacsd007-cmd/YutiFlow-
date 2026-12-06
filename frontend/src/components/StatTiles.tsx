import { ArrowUpRight } from "lucide-react";
import { Link } from "react-router-dom";
import { useLanguage } from "./Language";

export function StatTiles({ metrics, compact = false }: {
  metrics: { label: string; value?: string; detail: string; to: string }[];
  compact?: boolean;
}) {
  const { t } = useLanguage();
  return <ul className={`mono-stats${compact ? " mono-stats--compact" : ""}`}>
    {metrics.map(({ label, value, detail, to }) => <li key={label}>
      <Link to={to}>
        <span className="mono-stat-label">{t(label)}<ArrowUpRight size={18} aria-hidden="true" /></span>
        <strong>{value ?? <><span aria-hidden="true">—</span><span className="sr-only">{t("Not available")}</span></>}</strong>
        <span className="mono-stat-detail">{t(detail)}</span>
      </Link>
    </li>)}
  </ul>;
}
