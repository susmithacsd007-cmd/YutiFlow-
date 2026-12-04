export interface DisruptionDraft {
  orderId: string;
  type: "material_delay" | "member_unavailable" | "other";
  details: string;
  affectedMemberId?: number;
  affectedMaterialId?: number;
}

export interface RecoveryOption {
  label: string;
  completion: string;
  impact: string;
  assumption: string;
}

export interface Extraction {
  draft: DisruptionDraft;
  traces: string[];
  questions?: string[];
  investigation?: {
    get_affected_orders?: string[];
    get_order_state?: RecoveryComparison["order"];
    get_resource_state?: RecoveryComparison["resources"];
    simulate_recovery?: Omit<RecoveryComparison, "planId" | "candidateId" | "proposedDueAt">;
  };
}

export interface DisruptionAdapter {
  extract(text: string): Promise<Extraction>;
  record(draft: DisruptionDraft, key: string): Promise<{ id: string; options: RecoveryOption[] }>;
}


export interface RecoveryComparison {
  planId: number;
  candidateId: number;
  order: { orderId: string; revision: number; dueAt: string; quantity: number; accepted: number };
  resources: {
    confirmedUnassignedHours: number;
    confirmedWindows: number;
    materials: { materialId: number; unit: string; verifiedFree: number; incoming: number; eta: string | null }[];
  };
  affectedOrders: string[];
  limitingResources: string[];
  remainingQuantity: number;
  onTimeQuantity: number | null;
  expectedCompletion: string | null;
  additionalCost: number | null;
  estimatedMemberEarnings: number | null;
  proposedDueAt: string;
  options: { action: string; status: string; requiredAgreements: string[]; explanation: string }[];
}
