import { LoaderCircle } from "lucide-react";
import { Link } from "react-router-dom";
import { daysUntil } from "../api/dates";
import { isActiveOrder, productionStarted, orderRisk } from "../api/orderStatus";
import { withOrder } from "../api/orderContext";
import { formatAlert } from "../locales/alerts";
import { useLanguage } from "./Language";
import { StatusIndicator } from "./StatusIndicator";
import type { Dashboard, Order, Variant } from "../types/orders";

const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
export const money = (cents: number) => currency.format(cents / 100);
export { dateLabel, dateTimeLabel, deadlineLabel } from "../api/dates";

export function quantityLabel(quantity: number, unit: string, label = (value: string) => value, locale = "en-IN") {
  const words: Record<string, string> = { piece: "pieces", bag: "bags", jar: "jars", unit: "units" };
  return `${new Intl.NumberFormat(locale).format(quantity)} ${label(quantity === 1 ? unit : words[unit] ?? unit)}`;
}
export function orderLabel(item: Order["items"][number], catalog: Variant[]) {
  const variant = catalog.find((entry) => entry.id === item.variantId);
  const version = variant?.versions.find((entry) => entry.id === item.versionId);
  return variant && version ? `${variant.label} · ${version.label}` : item.versionId;
}

export function OrderStatus({ status }: { status: Order["status"] }) {
  const { t } = useLanguage();
  const label = status.replaceAll("_", " ");
  const tone = ["confirmed", "ready", "delivered", "closed"].includes(status) ? "safe" : "pending";
  return <StatusIndicator tone={tone} icon={status === "in_production" ? LoaderCircle : undefined}>{t(label[0].toUpperCase() + label.slice(1))}</StatusIndicator>;
}

export function OrderDeadlineStatus({ order }: { order: Order }) {
  if (!isActiveOrder(order)) return null;
  const remaining = daysUntil(order.deadline);
  if (remaining < 0) return <StatusIndicator tone="critical">Delivery overdue</StatusIndicator>;
  if (remaining === 0 || remaining === 1) return <StatusIndicator tone="warning">{remaining === 0 ? "Due today" : "Due tomorrow"}</StatusIndicator>;
  return null;
}

export function OrderOperationalStatus({ order }: { order: Order }) {
  const { t } = useLanguage();
  return <div className="order-status-group">
    <OrderStatus status={order.status} />
    {order.status === "confirmed" && productionStarted(order) &&
      <StatusIndicator tone="pending" icon={LoaderCircle}>{t("In production")}</StatusIndicator>}
  </div>;
}

export function OrderRisk({ order, alerts }: { order: Order; alerts: Dashboard["alerts"] }) {
  const { t, language } = useLanguage();
  const risk = orderRisk(order, alerts);
  if (!risk) return null;
  return <div className="order-risk">
    <StatusIndicator tone={risk.tone}>{t("At risk")}</StatusIndicator>
    <p>{formatAlert(language, risk.reason, risk.message)}</p>
    <Link className="inline-link" to={withOrder("/yukti-ai", order.id)}>{t("Review problem")}</Link>
  </div>;
}
