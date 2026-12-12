import { request } from "./client";
import type { Language } from "../components/Language";

export type GroupProfile = {
  name: string; preferred_language: Language; revision: number; pending: boolean;
  organization_type: string | null; member_count: number | null; products: string[];
};
export type Material = {id: number; name: string; stock_unit: string; archived_at: string | null};
export type Lot = {id: number; material_id: number; location_id: number | null; balance: string; status: string; quality_status: string | null; expires_at: string | null};
export type StockSuggestion = {name: string; quantity: string; unit: string};
export type StockLine = StockSuggestion & {unit_cost: string | null};
export type StockAddition = {location_id?: number; items: StockLine[]};
export type StockReview = {location: string; fingerprint: string; items: (StockLine & {total_cost: string | null; lot_id?: number})[]};

export const workspaceApi = {
  profile: () => request<GroupProfile>("/workspace/profile"),
  materials: () => request<Material[]>("/inventory/materials"),
  lots: () => request<Lot[]>("/inventory/lots"),
  suggest: (transcript: string, language: Language) => request<{items: StockSuggestion[]; unresolved: string[]}>("/inventory/intake/suggest", {transcript, language}),
  review: (body: StockAddition) => request<StockReview>("/inventory/intake/review", body),
  confirm: (body: StockAddition & {fingerprint: string}, key: string) => request<Omit<StockReview, "fingerprint">>("/inventory/intake/confirm", body, key),
};
