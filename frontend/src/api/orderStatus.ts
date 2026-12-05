import type { Dashboard, Order } from "../types/orders";

export const isActiveOrder = (order: Order) => ["confirmed", "in_production", "ready"].includes(order.status);
export const productionStarted = (order: Order) => order.status === "in_production" || (order.status === "confirmed" && order.accepted > 0);

export function alertTone(category?: string) {
  const value = category?.trim().toLowerCase() ?? "";
  if (/^(resolved|closed|safe|normal|on track)\b/.test(value)) return "safe";
  if (value === "confirmed operational risk" || /^critical\b/.test(value)) return "critical";
  if (/^(pending|unknown|information needs confirmation|unverified)\b/.test(value)) return "pending";
  return "warning";
}

export function orderRisk(order: Order, alerts: Dashboard["alerts"]) {
  if (!isActiveOrder(order)) return undefined;
  const matching = alerts.filter(alert => alert.orderId === order.id);
  const critical = matching.find(alert => alertTone(alert.category) === "critical");
  const warning = matching.find(alert => alertTone(alert.category) === "warning");
  const alert = critical ?? warning;
  return alert && { tone: critical ? "critical" as const : "warning" as const, reason: alert.detail,
    ...(alert.message ? { message: alert.message } : {}) };
}

export function alertCopy(text: string) {
  return text.replace(/ask the coordinator for a fresh count before planning a dispatch\./gi, "Please confirm today's production count before planning dispatch.")
    .replace(/ask the member for an update\. Missing reports do not establish missed work\./gi, "Please confirm current production with the member.");
}
