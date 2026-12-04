import { request } from "./client";
import type { MaterialAvailability } from "../types/orders";

export interface SetupMember {
  id: number;
  name: string;
  phone: string | null;
  workMode: string | null;
  active: boolean;
  skills: string[];
  schedule: { days: number[]; startsAt: string; endsAt: string } | null;
  windows: { id: number; startsAt: string; endsAt: string; hours: number; status: string; source: string | null }[];
}

export interface SetupData {
  members: SetupMember[];
  products: {id: number; name: string; category: string}[];
  variants: {id: number; productId: number; name: string; sku: string | null; attributes: Record<string, unknown>}[];
  versions: {id: number; variantId: number | null; productId: number; versionNo: number; unit: string; status: string;
    tasks: {name: string; hoursPerUnit: number | null; payMethod: string | null; payRate: number | null}[];
    bom: {name: string; unit: string; quantity: number; basis: string; unitCost: number}[]}[];
  attributeSets: {id: number; name: string; keys: string[]}[];
  materials: MaterialAvailability[];
}

export const setupApi = {
  load: () => request<SetupData>("/setup"),
  save: (path: string, body: unknown, key: string) => request<{id: number}>(`/setup/${path}`, body, key),
  register: (body: Record<string, string>) => request<{email: string}>("/auth/register", body),
};
