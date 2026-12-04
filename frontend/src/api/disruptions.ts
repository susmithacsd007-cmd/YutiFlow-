import { isLive, request } from "./client";
import { recoveryFixtures } from "../mocks/disruptions";
import type { DisruptionAdapter, DisruptionDraft, Extraction, RecoveryComparison } from "../types/disruptions";
import { ordersApi } from "./orders";
import { findOrderReferences } from "./orderContext";

const storageKey = "yuktiflow.demo.disruptions.v1";

export const disruptionAdapter: DisruptionAdapter = {
  async extract(text) {
    if (isLive) return request<Extraction>("/events/preview", { message: text });
    const details = text.trim();
    if (!details) throw new Error("Enter a disruption to preview.");
    const type = /unavailable|absent|cannot work|can't work/i.test(details) ? "member_unavailable"
      : /fabric|material|supplier|stock|delivery/i.test(details) ? "material_delay" : "other";
    const orderId = findOrderReferences(details)[0] ?? "";
    return {
      draft: { orderId, type, details },
      traces: ["Mock extraction classified the typed text.", "Coordinator review is required before recording."],
    };
  },
  async record(draft, key) {
    if (isLive) {
      const result = await request<{ id: string }>("/disruptions", draft, key);
      return { ...result, options: [] };
    }
    const order = await ordersApi.get(draft.orderId);
    if (order?.status !== "confirmed" || !draft.details.trim()) {
      throw new Error("Select a confirmed order and enter disruption details.");
    }
    const records: (DisruptionDraft & { id: string })[] = JSON.parse(sessionStorage.getItem(storageKey) ?? "[]");
    const id = `DEMO-D${records.length + 1}`;
    sessionStorage.setItem(storageKey, JSON.stringify([...records, { ...draft, details: draft.details.trim(), id }]));
    return { id, options: structuredClone(recoveryFixtures[draft.type]) };
  },
};


export const recoveryApi = {
  simulate(orderId: string, disruptionId: number, proposedDueAt: string, key: string) {
    return request<RecoveryComparison>(`/orders/${encodeURIComponent(orderId)}/simulate`, { disruptionId, proposedDueAt }, key);
  },
  validate(planId: number, candidateId: number) {
    return request<{ current: boolean; revision: number }>(`/recovery-plans/${planId}/validate`, { candidateId });
  },
  approve(planId: number, input: { candidateId: number; revision: number; confirmed: boolean; customerAgreement: string }, key: string) {
    return request<{ order_version: number }>(`/recovery-plans/${planId}/approve`, input, key);
  },
};
