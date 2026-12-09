from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from unittest import TestCase

from backend_pg.engines.inventory import LotBalance, availability, purchase_quantity, stock_quantity


class InventoryEngine(TestCase):
    def test_scoped_stock_and_expiry(self):
        now = datetime.now(timezone.utc)
        rows = [
            LotBalance(1, "verified", now, None, D(80), D(40)),
            LotBalance(2, "verified", now, None, D(50), D(50)),
            LotBalance(1, "verified", now-timedelta(days=1), now, D(99), D(0)),
            LotBalance(1, "expected", now, None, D(40), D(0)),
            LotBalance(1, "received", now, None, D(7), D(0)),
        ]
        result = availability(rows, location=1, needed_at=now, required=D(77))
        self.assertEqual((result["physical"], result["reserved"], result["free"]), (80, 40, 40))
        self.assertEqual((result["shortage"], result["conditional"]), (37, 40))

    def test_pack_and_units(self):
        self.assertEqual(purchase_quantity(D(37), D(25), D(60), whole_packs=True), 75)
        self.assertEqual(purchase_quantity(D(0), D(25), D(60), whole_packs=True), 0)
        self.assertEqual(stock_quantity(D(1500), "g", "kg"), D("1.5"))
        with self.assertRaises(ValueError):
            stock_quantity(D(1), "l", "kg")
