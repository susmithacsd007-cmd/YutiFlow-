import { request } from "./client";

export interface Statement {
  memberId: number;
  name: string;
  eligibleCents: number;
  advanceCents?: number;
  paidCents?: number;
  pendingCents?: number;
  lines: {allocationId: number; accepted: number; rate: string; eligibleCents: number}[];
}
export interface Earnings {
  orderId: string;
  statements: Statement[];
  unsupported: {allocationId: number; method: string}[];
  policy: {minimumAttendance: number; requiresAllMemberAgreements: boolean};
  revisions: {
    id: number; revision: number; current: boolean; approvedAt: string | null; approvedBy: number | null;
    approval: {meetingDate: string; attendance: number; resolution: string; evidence: string} | null;
    statements: Statement[];
    reviews: {memberId: number; status: string; source: string; note: string; recordedAt: string; recordedBy: number}[];
  }[];
  payments: {id: number; memberId: number; settlementId: number | null; kind: string; amountCents: number; reference: string | null;
    paidAt: string; voidedAt: string | null; voidReason: string | null}[];
}
export const earningsApi = {
  load: (order: string) => request<Earnings>(`/orders/${encodeURIComponent(order)}/earnings`),
  write: (path: string, payload: unknown, key: string) => request<{id: number}>(path, payload, key),
};
