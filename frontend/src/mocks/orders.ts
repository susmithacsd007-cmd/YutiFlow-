import type { MaterialAvailability, Order, ManufacturingVersion } from "../types/orders";

interface MockVersion extends ManufacturingVersion {
  materialCents: number;
  labourCents: number;
  overheadCents: number;
  marginPercent: number;
  materialId: string;
  materialPerUnit: number;
  minutesPerUnit: number;
}

export const variants: { id: string; label: string; versions: MockVersion[] }[] = [
  { id: "tote-blue", label: "Tote bag · Medium · Blue", versions: [
    { id: "tote-blue-v2", label: "Version 2", unit: "piece", materialCents: 5500, labourCents: 3500,
      overheadCents: 1000, marginPercent: 15, materialId: "fabric", materialPerUnit: 0.5, minutesPerUnit: 12 },
    { id: "tote-blue-v1", label: "Version 1", unit: "piece", materialCents: 5200, labourCents: 3600,
      overheadCents: 1000, marginPercent: 15, materialId: "fabric", materialPerUnit: 0.6, minutesPerUnit: 14 },
  ] },
  { id: "tote-red", label: "Tote bag · Large · Red", versions: [
    { id: "tote-red-v1", label: "Version 1", unit: "piece", materialCents: 6800, labourCents: 4200,
      overheadCents: 1000, marginPercent: 15, materialId: "fabric", materialPerUnit: 0.75, minutesPerUnit: 15 },
  ] },
  { id: "pickle-mild", label: "Mango pickle · 250 g · Mild", versions: [
    { id: "pickle-mild-v1", label: "Version 1", unit: "jar", materialCents: 3600, labourCents: 1200,
      overheadCents: 700, marginPercent: 20, materialId: "mango", materialPerUnit: 0.25, minutesPerUnit: 8 },
  ] },
];

export const materials: Omit<MaterialAvailability, "reserved">[] = [
  { id: "fabric", name: "Cotton fabric", unit: "m", physical: 200, incoming: 80, eta: "2026-12-10" },
  { id: "mango", name: "Mango", unit: "kg", physical: 60, incoming: 15, eta: "2026-12-08" },
];

export const demoOrders: Order[] = [
  { id: "YF-101", revision: 1, status: "confirmed", customer: "Synthetic Market Collective", deadline: "2026-12-11",
    items: [{ variantId: "tote-blue", versionId: "tote-blue-v2", quantity: 500, unit: "piece", offeredPrice: "125.00" }],
    accepted: 180, pendingHandovers: 2 },
  { id: "YF-102", revision: 1, status: "confirmed", customer: "Synthetic Community Store", deadline: "2026-12-12",
    items: [{ variantId: "pickle-mild", versionId: "pickle-mild-v1", quantity: 48, unit: "jar", offeredPrice: "75.00" }],
    accepted: 24, pendingHandovers: 1 },
];
