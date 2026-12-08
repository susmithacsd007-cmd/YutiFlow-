from decimal import Decimal as D
from unittest import TestCase

from backend_pg.engines.manufacturing import convert, estimate, expected_yield, fair_price, material_quantity, starts


class ManufacturingEngine(TestCase):
    def test_reference_yield_waste_and_units(self):
        self.assertEqual(starts(100,D(".9")),112)
        self.assertEqual(expected_yield(D(".9"),D(".5")),D(".95"))
        self.assertEqual(starts(100,D(".95")),106)
        self.assertAlmostEqual(material_quantity(D(100),1,"gross",D(".1")),D("111.111111"),places=5)
        self.assertEqual(material_quantity(D(100),1,"net",D(".1")),D(110))
        self.assertEqual(convert(D(1500),"g","kg"),D("1.5"))
        self.assertEqual(convert(D(1),"jar","jar"),D(1))
        with self.assertRaises(ValueError):
            convert(D(1),"kg","l")

    def test_margin_markup_ceiling_and_below_floor(self):
        self.assertEqual(fair_price(D(75),1,D(0),"margin",D(".2"),D(75))["target_price"],D("93.75"))
        self.assertEqual(fair_price(D(75),1,D(0),"markup",D(".2"),D(75))["target_price"],D("90"))
        result=fair_price(D("67.80"),1,D(".02"),"margin",D(".15"),D(69))
        self.assertEqual(result["minimum_price"],D("69.19"))
        self.assertEqual(result["target_price"],D("81.69"))
        self.assertTrue(result["below_floor"])
        self.assertIsNone(fair_price(D(75),1,D(0),"margin",D(0),D(0))["margin"])
        with self.assertRaises(ValueError):
            fair_price(D(75),1,D(".2"),"margin",D(".8"),D(75))

    def test_costs_use_planning_starts_and_explicit_pay_bases(self):
        profile={"planning_yield":D(".9"),"first_pass_yield":D(".9"),"rework_recovery":D(".5"),
            "rework_cost_per_failure":D(2),"batch_size":D(50),"fixed_overhead":D(10),
            "variable_overhead":D(2),"packaging":D(1),"delivery":D(5),"fee":D(0),"pricing_method":"margin","target":D(".2")}
        bom=[{"material_id":1,"quantity":D(100),"basis":"unit","waste_basis":"net","wastage":D(0),
              "unit":"g","cost_unit":"kg","unit_cost":D(10)},
             {"material_id":2,"quantity":D(2),"basis":"batch","waste_basis":"gross","wastage":D(0),
              "unit":"kg","cost_unit":"kg","unit_cost":D(1)}]
        tasks=[{"kind":"active","duration_basis":"per_unit","hours":D(".5"),"setup_hours":D(1),
                "pay_basis":basis,"rate":D(1),"piece_basis":"saleable" if basis=="piece" else None,
                "paid_days":2 if basis=="daily" else None} for basis in ("piece","hour","batch","task","daily")]
        result=estimate(profile,bom,tasks,100,D(20))
        self.assertEqual(result["planned_starts"],112)
        self.assertEqual(result["expected_starts_information_only"],106)
        self.assertEqual(result["materials"],D(118))
        self.assertEqual(result["labour"],D(163))
        self.assertEqual(result["rework"],D("22.4"))
        self.assertEqual(result["overhead"],D(234))
        self.assertEqual(result["total_cost"],D("642.4"))
        self.assertEqual(estimate({**profile,"delivery":None},bom,tasks,100,D(20))["missing"],["delivery"])
        with self.assertRaises(ValueError):
            estimate({**profile,"planning_yield":D(".97")},bom,tasks,100,D(20))
        with self.assertRaises(ValueError):
            material_quantity(D(1),1,"gross",D(1))
