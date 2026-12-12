import { request } from "./client";

export type Amount = string | number;
export type Policy = {version: number; minimum_voters: number; minimum_yes_fraction: Amount};
export type Options = {
  catalogue: {product: string; variant: string; variant_id: number; version_id: number; version_no: number; finished_unit: string; task_id: number; task: string; proposed_pay: {rate: string}}[];
  locations: {id: number; name: string}[]; policies: Policy[];
};
export type Order = {id: number; order_no: string; customer_name: string; due_at: string; status: string; current_version: number;
  customer_contact?: string; delivery_terms?: string; delivery_location?: string; planning_location_id?: number;
  items?: {id: number; product_version_id: number; quantity: Amount; offered_unit_price: Amount}[]};
export type Price = {status: string; total_cost: Amount; minimum_price: Amount; target_price: Amount; profit: Amount; below_floor: boolean; missing?: string[]};
export type Quote = {revision: number; order_version: number; snapshot: {agreed_value: Amount; lines: {production_estimate: Price | null; finished_stock_units: Amount}[]}};
export type Evaluation = {revision: number; snapshot: {verdict: string; fingerprint: string; quote_revision: number; missing: string[]; binding: string[];
  estimated_completion: string | null; estimated_cash_required: Amount; assumptions: string[];
  schedule_gap?: {required_minutes: Amount; available_minutes: Amount} | null;
  allocation_reasons: Record<string, {required_skill: string; assigned_minutes: Amount; estimated_earnings: Amount; remaining_daily_minutes: Amount}>}};
export type Inspection = {id: number; accepted: Amount; rejected: Amount; rework: Amount; reinspection_of_id: number | null; reason: string | null};
export type Collection = {id: number; quantity: Amount; inspections: Inspection[]};
export type Report = {id: number; allocation_id: number; quantity: Amount; member_name: string; collections: Collection[]};
export type Earning = {id: number; inspection_id: number; member_name: string; amount: string; paid: string; proposal_id: number | null;
  item_id: number | null; approved_at: string | null; policy_version: number | null;
  voters: {member_id: number; name: string; approves: boolean | null}[]};
export type Workspace = {order: Order; quotes: Quote[]; evaluations: Evaluation[]; reports: Report[]; earnings: Earning[];
  offers: {id: number; member_id: number; member_name: string; allocation_id: number | null; quantity: Amount; starts_at: string; ends_at: string; terms: {rate: string}}[];
  progress: {items: {order_item_id: number; planned: Amount; reported: Amount; collected: Amount; accepted: Amount; rejected: Amount; rework_pending: Amount}[];
    risks: {id: string; cause: string; reason: string; severity: string;
      evidence: {allocation_id?: number; member_id?: number; remaining?: Amount}}[]; missing_risk_evidence: string[]}};
export type PayApproval = {id: number; task_id: number; product_version_id: number; policy_version: number; terms: {rate: string; basis: string}; approved_at: string | null;
  task: string; product: string; own_vote: boolean | null; voters: {member_id: number; name: string; approves: boolean | null}[]};
export const workflow = {
  options: () => request<Options>("/workflow/options"),
  list: () => request<Order[]>("/workflow/orders"),
  order: (id: string) => request<Workspace>(`/workflow/orders/${encodeURIComponent(id)}`),
};
export const money = (amount: Amount | undefined, language = "en") => amount === undefined ? "Unavailable" : new Intl.NumberFormat(`${language}-IN`, {style: "currency", currency: "INR"}).format(Number(amount));
export const dateTime = (value: string, language = "en") => new Date(value).toLocaleString(`${language}-IN`);
