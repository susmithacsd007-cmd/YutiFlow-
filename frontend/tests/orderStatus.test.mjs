import { test } from "node:test";
import assert from "node:assert/strict";
import { orderRisk, productionStarted } from "../src/api/orderStatus.ts";

test("accepted production provides a display signal without changing lifecycle", () => {
  const order = { id: "YF-101", status: "confirmed", accepted: 180 };
  assert.equal(productionStarted(order), true);
  assert.equal(order.status, "confirmed");
  assert.equal(productionStarted({ status: "confirmed", accepted: 0 }), false);
});

test("risk is based on linked operations, not missing data or another order", () => {
  const order = { id: "YF-101", status: "confirmed" };
  const warning = { orderId: "YF-101", category: "Potential risk", detail: "Material shortage" };
  const critical = { orderId: "YF-101", category: "Confirmed operational risk", detail: "Capacity changed" };
  assert.equal(orderRisk(order, [{ ...warning, orderId: "YF-102" }]), undefined);
  assert.equal(orderRisk(order, [{ ...warning, category: "Information needs confirmation" }]), undefined);
  assert.deepEqual(orderRisk(order, [warning, critical]), { tone: "critical", reason: "Capacity changed" });
  assert.equal(orderRisk({ ...order, status: "closed" }, [critical]), undefined);
});
