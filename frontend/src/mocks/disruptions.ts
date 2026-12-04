import type { DisruptionDraft, RecoveryOption } from "../types/disruptions";

export const recoveryFixtures: Record<DisruptionDraft["type"], RecoveryOption[]> = {
  material_delay: [
    { label: "Wait for the delivery", completion: "After the revised supplier ETA", impact: "Avoids changing the work assignment", assumption: "Updated arrival date is confirmed by the supplier." },
    { label: "Review other stock", completion: "Depends on a stock check", impact: "Could keep part of the order on schedule", assumption: "Compatible unreserved stock is available." },
  ],
  member_unavailable: [
    { label: "Review a replacement slot", completion: "Depends on confirmed member availability", impact: "May move work to another member", assumption: "A qualified member agrees to take the work." },
    { label: "Review a later handover", completion: "Depends on customer agreement", impact: "Keeps the original assignment pending review", assumption: "The member and customer agree to the revised date." },
  ],
  other: [
    { label: "Keep the current plan under review", completion: "Unknown", impact: "Maintains current commitments while facts are collected", assumption: "The coordinator checks the affected resources." },
    { label: "Review a revised deadline", completion: "Unknown", impact: "May allow time to resolve the issue", assumption: "The customer agrees to a new date." },
  ],
};
