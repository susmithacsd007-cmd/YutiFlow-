export interface ManufacturingVersion {
  id: string;
  label: string;
  unit: string;
}

export interface Variant {
  id: string;
  label: string;
  versions: ManufacturingVersion[];
}

export interface OrderItemInput {
  variantId: string;
  versionId: string;
  quantity: number;
  unit: string;
  offeredPrice: string;
}

export interface DraftInput {
  customer: string;
  deadline: string;
  items: OrderItemInput[];
}

export type OrderState = "draft" | "checked" | "confirmed" | "in_production" | "ready" | "delivered" | "closed" | "cancelled";

export interface Order extends DraftInput {
  id: string;
  revision: number;
  status: OrderState;
  accepted: number;
  pendingHandovers?: number;
  priceOverride?: string | null;
}

export interface LineEvaluation {
  label: string;
  unit: string;
  materialCents: number;
  labourCents: number;
  overheadCents: number;
  costCents: number;
  floorCents: number;
  offeredCents: number;
  marginPercent: number | null;
  feasibleQuantity: number;
  belowFloor: boolean;
}

export interface Evaluation {
  revision: number;
  items: LineEvaluation[];
  feasible: boolean;
  limitingResources: string[];
  assumptions: string[];
}

export interface MaterialAvailability {
  id: string;
  name: string;
  unit: string;
  physical: number;
  reserved: number;
  incoming: number;
  eta: string | null;
}

export interface Dashboard {
  activeOrders: Order[];
  registeredMembers: number;
  confirmedMembers: number;
  pendingHandovers: number | null;
  materials: MaterialAvailability[];
  alerts: { title: string; detail: string; lastConfirmed: string | null; category?: string; orderId?: string;
    message?: { code: "fabric_delivery_window"; arrival: string; deadline: string; remaining: number }
      | { code: "confirm_production_count" } }[];
}

export interface OrdersApi {
  readonly mode: "demo" | "live";
  readonly supportsMultiItemConfirmation: boolean;
  dashboard(): Promise<Dashboard>;
  catalog(): Promise<Variant[]>;
  list(): Promise<Order[]>;
  get(id: string): Promise<Order | undefined>;
  saveDraft(input: DraftInput, key: string): Promise<Order>;
  evaluate(id: string): Promise<Evaluation>;
  confirm(id: string, input: { revision: number; acknowledged: boolean; reason: string }, key: string): Promise<Order>;
}
