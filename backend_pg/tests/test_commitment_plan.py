from datetime import datetime, timedelta, timezone
from unittest import TestCase

from backend_pg.engines.commitment_plan import commitment_plan


class CommitmentPlanTests(TestCase):
    def test_finished_and_material_pools_are_shared_across_lines(self):
        now=datetime.now(timezone.utc)
        lot={"id":1,"status":"verified","quality_status":"accepted","available_at":now,
             "expires_at":None,"balance":"100"}
        line={"product_version_id":3,"finished_stock_units":2,"production_estimate":{"material_requirements":[
            {"material_id":8,"quantity":"60","unit":"m"}]}}
        result=commitment_plan({"lines":[{**line,"id":10},{**line,"id":11}]},
            {"as_of":now,"deadline":now+timedelta(days=1),
             "finished":[{"id":3,"product_version_id":3,"free":"3","expires_at":None}],
             "stock":[{"material":8,"lots":[lot],"claims":[{"lot_id":1,"status":"active","remaining":"5"}]}]})
        self.assertEqual(result["items"][0]["materials"][0]["lots"][0]["quantity"],"60.0000")
        self.assertEqual(result["items"][1]["materials"][0]["lots"][0]["quantity"],"35.0000")
        self.assertEqual([s["kind"] for s in result["shortages"]],["finished","material"])
