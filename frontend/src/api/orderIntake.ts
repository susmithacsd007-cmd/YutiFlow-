import type { OrderIntakeAdapter } from "../types/orderIntake";

// A future authorized API can implement extract. Mailbox access, job handling
// and coordinator notifications belong on the server and are outside this adapter.
export function getOrderIntakeAdapter(): OrderIntakeAdapter {
  return { connected: false };
}
