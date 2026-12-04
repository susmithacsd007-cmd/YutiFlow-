import { isLive, request } from "../api/client";
import { useQuery } from "../api/useQuery";
import { Chip } from "./ui";

async function connectionLabel() {
  if (!isLive) return "Synthetic data";
  const health = await request<{ database?: string; synthetic?: boolean }>("/health");
  if (health.database === "sqlite") return health.synthetic ? "Live SQLite · Synthetic" : "Live SQLite";
  const ready = await request<{ status?: string; engine?: string }>("/ready");
  return ready.status === "ready" && ready.engine === "postgresql"
    ? "Live PostgreSQL"
    : "Database status unverified";
}

export default function DatabaseBadge() {
  const { data, error } = useQuery(connectionLabel);
  return <Chip tone={error ? "amber" : "neutral"}>{isLive ? error ? "Database status unverified" : data ?? "Checking connection…" : "Synthetic data"}</Chip>;
}
