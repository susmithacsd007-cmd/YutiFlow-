from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
import unittest

from backend_pg.engines.feasibility import Commitment, Stock, Window, estimate
from backend_pg.engines.pricing import Material, Task, money_cents, quote, validate_confirmation
from backend_pg.engines.recovery import compare


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 5, 8, tzinfo=UTC)
        self.task = Task(D("0.5"), D("10"), "unit")
        self.home_member = Window(1, self.now, self.now + timedelta(hours=4), D("4"), frozenset({"sew"}), True)
        self.snapshot = dict(quantity=8, materials={"cloth": D("0.5")}, stock={"cloth": Stock(D("8"), D("4"))},
                             skill="sew", task=self.task, windows=[self.home_member], commitments=[], now=self.now)
        self.due = self.now + timedelta(hours=4)

    def test_reference_pricing_and_below_floor(self):
        result = quote(quantity=3, offered=D("40"), materials=[Material(D("0.5"),D("50"))],
                       tasks=[Task(D("0.25"),D("12"),"unit")], target=D("0.20"))
        self.assertEqual((result.cost_per_unit, result.production_cost, result.price_floor_cents),
                         (D("37"), D("111"), 4625))
        self.assertEqual((result.expected_profit, result.margin_percent), (D("9"), D("7.5")))
        self.assertTrue(result.below_floor)
        with self.assertRaisesRegex(ValueError, "acknowledgment"):
            validate_confirmation(result, expected_version=1, current_version=1, acknowledged=True, reason=" ")
        with self.assertRaisesRegex(ValueError, "stale"):
            validate_confirmation(result, expected_version=1, current_version=2, acknowledged=True, reason="Synthetic")
        validate_confirmation(result, expected_version=1, current_version=1, acknowledged=True, reason="Synthetic")

    def test_rounding_waste_hourly_packaging_and_overhead(self):
        result = quote(quantity=3, offered=D("0"), materials=[Material(D("0.5"),D("40"),D("0.1"))],
                       tasks=[Task(D("0.25"),D("40"),"hour")], packaging=D("2"),
                       overhead_per_unit=D("1"), overhead_per_order=D("1"), target=D("0.10"), method="markup")
        self.assertEqual(result.material_per_unit, D("22"))
        self.assertEqual(result.labour_per_unit, D("10"))
        self.assertEqual(result.production_cost, D("106"))
        self.assertEqual(result.price_floor_cents, 3887)
        self.assertIsNone(result.margin_percent)
        self.assertEqual(money_cents(D("1.005")), 101)

    def test_reserved_and_missing_material_excluded(self):
        for stock, expected in [({}, 0), ({"cloth": Stock(D("8"),D("7"))}, 2)]:
            with self.subTest(stock=stock):
                result = estimate(deadline=self.due, **dict(self.snapshot, stock=stock))
                self.assertEqual(result.feasible_quantity, expected)
                self.assertIn("cloth", result.limiting_resources)

    def test_cross_order_booking_handover_and_no_phone_requirement(self):
        booking = Commitment(1, self.now + timedelta(hours=1), self.now + timedelta(hours=2), D("1"))
        result = estimate(deadline=self.due, handover=self.now + timedelta(hours=3),
                          **dict(self.snapshot, commitments=[booking]))
        self.assertEqual(result.feasible_quantity, 4)
        self.assertEqual([entry.quantity for entry in result.suggestions], [2,2])
        self.assertEqual(sum(entry.estimated_earnings for entry in result.suggestions), D("40"))
        self.assertTrue(all(not (entry.start < booking.end and entry.end > booking.start) for entry in result.suggestions))
        self.assertIn("confirmed_skill_capacity", result.limiting_resources)

    def test_booking_after_deadline_preserves_earlier_slot(self):
        booking = Commitment(1, self.now + timedelta(hours=3), self.now + timedelta(hours=4), D("1"))
        result = estimate(deadline=self.now + timedelta(hours=2), **dict(self.snapshot, commitments=[booking]))
        self.assertEqual(result.feasible_quantity, 4)

    def test_recovery_excludes_unavailable_unskilled_and_estimated(self):
        backup = Window(2, self.due, self.due + timedelta(hours=4), D("4"), frozenset({"sew"}), True)
        unskilled = Window(3, self.now, self.due, D("4"), frozenset({"pack"}), True)
        estimated = Window(4, self.now, self.due, D("4"), frozenset({"sew"}), False)
        before, after = compare(deadline=self.due, proposed_deadline=backup.end, unavailable_members=frozenset({1}),
                                **dict(self.snapshot, windows=[self.home_member, backup, unskilled, estimated]))
        self.assertEqual((before.result.feasible_quantity, after.result.feasible_quantity), (0, 8))
        self.assertEqual(after.required_agreement, "customer_and_member")
        self.assertEqual({entry.member_id for entry in after.result.suggestions}, {2})


if __name__ == "__main__":
    unittest.main()
