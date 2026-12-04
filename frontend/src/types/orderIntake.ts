/** An assisted intake only returns a review proposal. Saving a draft stays a separate user action. */
export interface IntakeSource {
  channel: "email" | "voice";
  text: string;
}

export interface IntakeProposal {
  customer?: string;
  deadline?: string;
  items: {
    description: string;
    variantId?: string;
    versionId?: string;
    quantity?: number;
    offeredUnitPrice?: string;
  }[];
  instructions?: string;
  questions: string[];
}

export type OrderIntakeAdapter =
  | { connected: false }
  | { connected: true; extract(source: IntakeSource, signal: AbortSignal): Promise<IntakeProposal> };
