import { request } from "./client";
import type { Amount, Workspace } from "./workflow";
import type { Language } from "../locales/resources";

export type Explanation = { summary: string; review_points: string[] };
export type AssistantAnswer = { explanation: Explanation | null };
export type Pricing = {
  status?: string; below_floor?: boolean; missing?: string[]; margin?: Amount | null;
  materials?: Amount; labour?: Amount; overhead?: Amount; packaging?: Amount; delivery?: Amount;
  rework?: Amount; fees?: Amount; total_cost?: Amount; minimum_price?: Amount;
  target_price?: Amount; offered_price?: Amount; profit?: Amount;
};
export type OrderReview = AssistantAnswer & { evidence: {
  status: string; deadline: string;
  quote?: { revision: number; order_value: Amount; lines: {
    finished_stock_units: Amount; finished_goods_cost_known: boolean; estimate: Pricing;
  }[] };
  feasibility?: { verdict: string; estimated_completion: string | null; estimated_cash_required: Amount;
    cash_trough: Amount | null; missing: string[]; binding: string[]; assumptions: string[];
    schedule_gap: {required_minutes: Amount; available_minutes: Amount} | null };
  workload?: { required_skill: string | null; assigned_minutes: Amount; remaining_daily_minutes: Amount; estimated_earnings: Amount }[];
  materials?: { name: string; unit: string; required: Amount; verified: Amount; stock_status: string }[];
  progress: { items: Workspace["progress"]["items"]; missing_risk_evidence: string[];
    risks: { cause: string; reason: string; severity: string; allocation_id: number | null }[] };
} };

export const issues = {
  member_unavailable: "Member unavailable",
  material_shortage: "Material shortage",
  material_delay: "Material delay",
  quality_failure: "Quality or rework issue",
  production_delay: "Production delay",
  other: "Other issue",
} as const;
export type Issue = keyof typeof issues;
type Disruption = { kind: Issue | null; affected_party: string | null; unfinished_work: string | null; questions: string[] };

export type Alternative = { feasibility: "feasible" | "conditional" | "infeasible"; completion: string; quantity: Amount;
  additional_cost: Amount; deadline_impact_seconds: Amount; reason: string | null };
export type RecoveryReview = AssistantAnswer & { evidence: {
  remaining: Amount; alternatives: (Alternative & { option: number })[]; reason: string | null; recommended_option: number | null;
} };
export type Simulation = { remaining: Amount; alternatives: (Alternative & {
  id: number; member_name: string; starts_at: string; rate: Amount;
})[]; reason: string | null };
export type RecoveryTerms = { id: number; starts_at: string; completion: string; quantity: Amount; rate: Amount };
export type MemberRecovery = RecoveryTerms & { order_no: string; withdrawal: boolean; consented: boolean };
export type RecoveryStatus = { reports: { id: number; type: string; raw_message: string; confirmed_at: string;
  member: string | null; material: string | null }[];
  reviews: (RecoveryTerms & { status: string; source_member: string; replacement: string;
    source_consented: boolean; replacement_consented: boolean })[] };

export const assistant = {
  review: (order: number, language: Language, quote_revision?: number) =>
    request<OrderReview>(`/assistant/orders/${order}/review`, {language, quote_revision}, undefined, "POST", 35000),
  disruption: (order: number, language: Language, description: string) =>
    request<Disruption>(`/assistant/orders/${order}/disruption`, {language, description}, undefined, "POST", 30000),
  recovery: (order: number, allocation_id: number, language: Language) =>
    request<RecoveryReview>(`/assistant/orders/${order}/recovery`, {allocation_id, language}, undefined, "POST", 35000),
  earnings: (language: Language) => request<AssistantAnswer>("/me/assistant/earnings", {language}, undefined, "POST", 30000),
};

export const recoveryApi = {
  order: (id: number) => request<RecoveryStatus>(`/production/orders/${id}/recovery`),
  simulate: (id: number, allocation: number) => request<Simulation>(`/production/orders/${id}/recovery/simulations?allocation_id=${allocation}`, {}, undefined, "POST", 30000),
  share: (id: number) => request(`/recovery/candidates/${id}/share`, {}),
  apply: (id: number, reference: FormDataEntryValue | null, key: string) => request(`/recovery/candidates/${id}/execute`, {reference}, key),
  myReviews: () => request<MemberRecovery[]>("/me/recovery"),
  consent: (id: number) => request(`/me/recovery/candidates/${id}/consent`, {reference: "Member consented in YuktiFlow"}),
};
