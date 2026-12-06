import type { Dashboard, Order } from "../types/orders";
import { daysUntil } from "./dates";
import { isActiveOrder, orderRisk, productionStarted } from "./orderStatus";

export function orderValue(order: Order) {
  if (!order.items.length) return undefined;
  let value = 0;
  for (const item of order.items) {
    if (!/^\d+(\.\d{1,2})?$/.test(item.offeredPrice) || !Number.isSafeInteger(item.quantity) || item.quantity <= 0) return undefined;
    const [whole, fraction = ""] = item.offeredPrice.split(".");
    value += (Number(whole) * 100 + Number(fraction.padEnd(2, "0"))) * item.quantity;
    if (!Number.isSafeInteger(value)) return undefined;
  }
  return value;
}

export function combinedValue(orders: Order[]) {
  let total = 0;
  for (const order of orders) {
    const value = orderValue(order);
    if (value === undefined) return undefined;
    total += value;
    if (!Number.isSafeInteger(total)) return undefined;
  }
  return total;
}

export const confirmed = (order: Order) => isActiveOrder(order) || ["delivered", "closed"].includes(order.status);
export const atRisk = (order: Order, alerts: Dashboard["alerts"]) =>
  Boolean(orderRisk(order, alerts)) || (isActiveOrder(order) && daysUntil(order.deadline) < 0);

export const orderFilters = [
  ["all", "All"], ["active", "Active orders"], ["draft", "Draft"], ["checked", "Pending confirmation"],
  ["confirmed", "Confirmed"], ["in_production", "In production"], ["ready", "Ready"],
  ["completed", "Completed"], ["cancelled", "Cancelled"], ["accepted", "Confirmed order value"], ["risk", "At risk"],
] as const;

export function matchesOrder(order: Order, filter: string, alerts: Dashboard["alerts"]) {
  switch (filter) {
    case "active": return isActiveOrder(order);
    case "confirmed": return order.status === "confirmed" && !productionStarted(order);
    case "in_production": return productionStarted(order);
    case "completed": return ["delivered", "closed"].includes(order.status);
    case "accepted": return confirmed(order);
    case "risk": return atRisk(order, alerts);
    case "all": return true;
    default: return order.status === filter;
  }
}

export function completion(orders: Order[]) {
  if (!orders.length || orders.some(order => order.items.length !== 1 || order.items[0].quantity <= 0 || !Number.isFinite(order.accepted))) return undefined;
  return Math.round(100 * orders.reduce((sum, order) =>
    sum + Math.max(0, Math.min(1, order.accepted / order.items[0].quantity)), 0) / orders.length);
}
