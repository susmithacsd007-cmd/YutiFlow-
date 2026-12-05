import { test } from "node:test";
import assert from "node:assert/strict";
import { calendarDay, daysUntil, shgDateTimeToIso, toShgDateTimeInput } from "../src/api/dates.ts";

test("Kolkata crosses midnight at 18:30 UTC", () => {
  assert.equal(calendarDay("2026-12-04T18:29:00Z"), "2026-12-04");
  assert.equal(calendarDay("2026-12-04T18:30:00Z"), "2026-12-05");
  assert.equal(daysUntil("2026-12-05", new Date("2026-12-04T18:29:00Z")), 1);
  assert.equal(daysUntil("2026-12-05", new Date("2026-12-04T18:30:00Z")), 0);
  assert.equal(daysUntil("2026-12-04", new Date("2026-12-04T18:30:00Z")), -1);
});

test("Kolkata time inputs preserve the instant used by backend timestamps", () => {
  assert.equal(toShgDateTimeInput("2026-12-04T18:30:00Z"), "2026-12-05T00:00");
  assert.equal(shgDateTimeToIso("2026-12-05T00:00"), "2026-12-04T18:30:00.000Z");
});
