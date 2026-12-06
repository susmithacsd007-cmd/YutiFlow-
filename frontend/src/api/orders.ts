import { dateLabel } from "./dates";
import { ApiError, isLive, request } from "./client";
import { demoOrders, materials, variants } from "../mocks/orders";
import type { DraftInput, Evaluation, Order, OrderItemInput, OrdersApi } from "../types/orders";

const sessionKey = "yuktiflow.demo.orders.v1";
const demoDate = "2026-12-03";
const sharedMinutes = 8400;

function read(): Order[] {
  const stored = sessionStorage.getItem(sessionKey);
  return stored ? JSON.parse(stored) : structuredClone(demoOrders);
}

function write(orders: Order[]) {
  sessionStorage.setItem(sessionKey, JSON.stringify(orders));
}

function profile(item: OrderItemInput) {
  const variant = variants.find((entry) => entry.id === item.variantId);
  const version = variant?.versions.find((entry) => entry.id === item.versionId);
  if (!variant || !version || item.unit !== version.unit) throw new Error("Select a valid variant, version and unit.");
  return { variant, version };
}

function cents(value: string) {
  if (!/^\d{1,7}(\.\d{1,2})?$/.test(value)) throw new Error("Enter a unit price with up to two decimal places.");
  const [major, minor = ""] = value.split(".");
  return Number(major) * 100 + Number(minor.padEnd(2, "0"));
}

function validate(input: DraftInput) {
  const date = new Date(`${input.deadline}T00:00:00Z`);
  if (!input.customer.trim() || Number.isNaN(date.valueOf()) ||
      date.toISOString().slice(0, 10) !== input.deadline || input.deadline < demoDate || !input.items.length) {
    throw new Error("Enter a customer, a deadline on or after the sample date, and at least one item.");
  }
  for (const item of input.items) {
    profile(item);
    cents(item.offeredPrice);
    if (!Number.isSafeInteger(item.quantity) || item.quantity < 1 || item.quantity > 100000) {
      throw new Error("Enter a whole quantity from 1 to 100,000.");
    }
  }
}

function remainingItems(order: Order) {
  return order.items.map((item, index) => ({ ...item, quantity: item.quantity - (index === 0 ? order.accepted : 0) }));
}

function availability(orders: Order[]) {
  const committed = orders.filter((order) => order.status === "confirmed").flatMap(remainingItems);
  const stock = materials.map((material) => ({
    ...material,
    reserved: committed.reduce((total, item) => {
      const { version } = profile(item);
      return total + (version.materialId === material.id ? item.quantity * version.materialPerUnit : 0);
    }, 0),
  }));
  const minutes = sharedMinutes - committed.reduce((total, item) => total + item.quantity * profile(item).version.minutesPerUnit, 0);
  return { stock, minutes };
}

function requireOrder(orders: Order[], id: string) {
  const order = orders.find((entry) => entry.id === id);
  if (!order) throw new Error("Order not found.");
  return order;
}

export function sampleCost(version: {materialCents: number; labourCents: number; overheadCents: number; marginPercent: number}) {
  const { materialCents, labourCents, overheadCents, marginPercent } = version;
  const costCents = materialCents + labourCents + overheadCents;
  return { materialCents, labourCents, overheadCents, costCents,
    floorCents: Math.ceil(costCents * 100 / (100 - marginPercent)) };
}

function evaluate(order: Order, orders: Order[]): Evaluation {
  validate(order);
  const { stock, minutes } = availability(orders.filter((entry) => entry.id !== order.id));
  const free = new Map(stock.map((material) => [material.id, material.physical - material.reserved]));
  let availableMinutes = minutes;
  const limiting = new Set<string>();
  const items = order.items.map((item) => {
    const { variant, version } = profile(item);
    const cost = sampleCost(version);
    const { costCents, floorCents } = cost;
    const offeredCents = cents(item.offeredPrice);
    const materialLeft = free.get(version.materialId) ?? 0;
    const materialCapacity = Math.floor(materialLeft / version.materialPerUnit);
    const labourCapacity = Math.floor(availableMinutes / version.minutesPerUnit);
    const feasibleQuantity = Math.max(0, Math.min(item.quantity, materialCapacity, labourCapacity));
    if (materialCapacity < item.quantity) limiting.add(stock.find((material) => material.id === version.materialId)?.name ?? "Materials");
    if (labourCapacity < item.quantity) limiting.add("Confirmed work hours");
    free.set(version.materialId, materialLeft - feasibleQuantity * version.materialPerUnit);
    availableMinutes -= feasibleQuantity * version.minutesPerUnit;
    return {
      label: `${variant.label} · ${version.label}`, unit: item.unit,
      ...cost, offeredCents,
      marginPercent: offeredCents === 0 ? null : (offeredCents - costCents) * 100 / offeredCents,
      feasibleQuantity, belowFloor: offeredCents < floorCents,
    };
  });
  return {
    revision: order.revision, items, feasible: items.every((item, index) => item.feasibleQuantity === order.items[index].quantity),
    limitingResources: [...limiting],
    assumptions: [
      "Synthetic stock and work-hour pool as of 3 December 2026. Existing commitments are deducted.",
      "Incoming stock is excluded. Draft lines use the remaining shared resources in their listed order.",
      "This estimate does not schedule dated shifts, validate delivery timing, or write to SQLite.",
    ],
  };
}

const mockOrdersApi: OrdersApi = {
  mode: "demo",
  supportsMultiItemConfirmation: false,
  async dashboard() {
    const orders = read();
    const activeOrders = orders.filter((order) => order.status === "confirmed");
    const fabricOrder = activeOrders.find(order => order.id === "YF-101");
    const fabric = materials.find(material => material.id === "fabric");
    const remaining = fabricOrder?.items.length === 1 ? Math.max(0, fabricOrder.items[0].quantity - fabricOrder.accepted) : 0;
    return {
      activeOrders, registeredMembers: 15, confirmedMembers: 11,
      pendingHandovers: activeOrders.reduce((total, order) => total + (order.pendingHandovers ?? 0), 0),
      materials: availability(orders).stock,
      alerts: [
        ...(fabricOrder && fabric?.eta && remaining > 0 ? [{ title: "Fabric ETA changed",
          detail: `Fabric is expected on ${dateLabel(fabric.eta)}, close to the ${dateLabel(fabricOrder.deadline)} delivery deadline. ${remaining} units still need acceptance. Check whether the order depends on this delivery.`,
          lastConfirmed: "2026-12-02", orderId: fabricOrder.id, category: "Potential risk",
          message: { code: "fabric_delivery_window" as const, arrival: fabric.eta, deadline: fabricOrder.deadline, remaining } }] : []),
        { title: "Production progress needs an update", detail: "180 tote bags were last marked accepted. Please confirm today's production count before planning dispatch.", lastConfirmed: "2026-12-01",
          message: { code: "confirm_production_count" } },
      ],
    };
  },
  async catalog() { return structuredClone(variants); },
  async list() { return read(); },
  async get(id) { return read().find((entry) => entry.id === id); },
  async saveDraft(input) {
    validate(input);
    const orders = read();
    const id = `YF-${Math.max(100, ...orders.map((entry) => Number(entry.id.slice(3)))) + 1}`;
    const order: Order = {
      ...structuredClone(input), customer: input.customer.trim(), id, revision: 1, status: "draft", accepted: 0, pendingHandovers: 0,
    };
    write([...orders, order]);
    return order;
  },
  async evaluate(id) {
    const orders = read();
    const order = requireOrder(orders, id);
    if (order.status !== "draft") throw new Error("Only drafts can be evaluated.");
    return evaluate(order, orders);
  },
  async confirm(id, input) {
    const orders = read();
    const order = requireOrder(orders, id);
    if (order.status !== "draft" || order.revision !== input.revision) throw new Error("Order changed. Refresh before confirming.");
    if (order.items.length !== 1) throw new Error("Multi-item confirmation is unavailable.");
    const result = evaluate(order, orders);
    if (!result.feasible) throw new Error("Shared resources are insufficient. Evaluate the draft again.");
    const belowFloor = result.items.some((item) => item.belowFloor);
    if (belowFloor && (!input.acknowledged || !input.reason.trim())) {
      throw new Error("Acknowledge the below-floor price and record a reason.");
    }
    order.status = "confirmed";
    order.revision += 1;
    if (belowFloor) order.priceOverride = input.reason.trim();
    write(orders);
    return order;
  },
};

const liveOrdersApi: OrdersApi = {
  mode: "live",
  supportsMultiItemConfirmation: false,
  dashboard: () => request("/dashboard"),
  catalog: () => request("/product-profiles"),
  list: () => request("/orders"),
  async get(id) {
    try {
      return await request<Order>(`/orders/${encodeURIComponent(id)}`);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return undefined;
      throw error;
    }
  },
  saveDraft: (input, key) => request("/orders", input, key),
  evaluate: (id) => request(`/orders/${encodeURIComponent(id)}/evaluate`, {}),
  confirm: (id, input, key) => request(`/orders/${encodeURIComponent(id)}/confirm`, input, key),
};

export const ordersApi = isLive ? liveOrdersApi : mockOrdersApi;

export async function postgresOrderMode() {
  return isLive && (await request<{ database?: string }>("/health")).database === "postgresql";
}

export function editPostgresDraft(id: string, input: DraftInput & { revision: number }, key: string) {
  return request<Order>(`/orders/${encodeURIComponent(id)}/edit`, input, key);
}
