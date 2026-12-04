import { StatusIndicator } from "./StatusIndicator";
import type { Order, Variant } from "../types/orders";

const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const date = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

export const money = (cents: number) => currency.format(cents / 100);
export const dateLabel = (value: string) => date.format(new Date(value));
const localDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const localTime = new Intl.DateTimeFormat("en-GB", { hour: "numeric", minute: "2-digit", hour12: true });
export function dateTimeLabel(value: string) {
  const instant = new Date(value);
  return `${localDate.format(instant)}, ${localTime.format(instant).toLowerCase()}`;
}
export function quantityLabel(quantity: number, unit: string) {
  const words: Record<string, string> = { piece: "pieces", bag: "bags", jar: "jars", unit: "units" };
  return `${quantity} ${quantity === 1 ? unit : words[unit] ?? unit}`;
}
export function deadlineLabel(value: string) {
  const now = new Date();
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.round((Date.parse(value.slice(0, 10)) - today) / 86_400_000);
  if (days === 0) return "Due today";
  if (days === 1) return "Due tomorrow";
  return days < 0 ? `${-days} ${days === -1 ? "day" : "days"} past deadline` : `${days} days remaining`;
}

export function orderLabel(item: Order["items"][number], catalog: Variant[]) {
  const variant = catalog.find((entry) => entry.id === item.variantId);
  const version = variant?.versions.find((entry) => entry.id === item.versionId);
  return variant && version ? `${variant.label} · ${version.label}` : item.versionId;
}

export function OrderStatus({ status }: { status: Order["status"] }) {
  const label = status.replaceAll("_", " ");
  const tone = ["confirmed", "ready", "delivered", "closed"].includes(status) ? "safe" : "pending";
  return <StatusIndicator tone={tone}>{label[0].toUpperCase() + label.slice(1)}</StatusIndicator>;
}

export function OrderDeadlineStatus({ order }: { order: Order }) {
  if (!["confirmed", "in_production", "ready"].includes(order.status)) return null;
  const deadline = new Date(/^\d{4}-\d{2}-\d{2}$/.test(order.deadline) ? `${order.deadline}T23:59:59` : order.deadline);
  if (!Number.isFinite(deadline.getTime())) return null;
  const remaining = deadline.getTime() - Date.now();
  if (remaining < 0) return <StatusIndicator tone="critical">Delivery overdue</StatusIndicator>;
  if (remaining <= 86_400_000) return <StatusIndicator tone="warning">Delivery due within 24 hours</StatusIndicator>;
  return null;
}
