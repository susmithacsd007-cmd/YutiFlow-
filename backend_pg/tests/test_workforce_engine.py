from decimal import Decimal as D
from unittest import TestCase

from backend_pg.engines.workforce import DailyWorker, capacity


class WorkforceEngine(TestCase):
    def test_indivisible_skill_and_conditional_bounds(self):
        workers=[
            DailyWorker(1,frozenset({"Stitching"}),"join",70,D(20)),
            DailyWorker(2,frozenset({"Stitching"}),"join",50,D(0)),
            DailyWorker(3,frozenset({"Packaging"}),"join",480,D(0)),
            DailyWorker(4,frozenset({"Stitching"}),"pending",None,D(0)),
            DailyWorker(5,frozenset({"Stitching"}),"join",120,D(40),D("1.5")),
        ]
        result=capacity(workers,"stitching",D(60))
        self.assertEqual(result["confirmed_upper_bound_units"],2)
        self.assertEqual([r["upper_bound_units"] for r in result["workers"]],[0,0,2])
        self.assertEqual(result["conditional_workers"],1)

    def test_missing_and_invalid_inputs(self):
        self.assertEqual(capacity([],None,None)["missing"],["skill","minutes_per_unit"])
        self.assertEqual(capacity([DailyWorker(1,frozenset({"A"}),"pending",None,D(0))],
                                  "A",D(10))["status"],"INSUFFICIENT_DATA")
        for value in (D(0),D("NaN"),D(-1)):
            with self.assertRaises(ValueError):
                capacity([],"A",value)
        with self.assertRaises(ValueError):
            capacity([DailyWorker(1,frozenset({"A"}),"join",60,D(0),D(0))],"A",D(10))
