"""Run against a freshly seeded disposable PostgreSQL reference database."""
from datetime import date, timedelta
import os
from unittest import TestCase, skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend_pg.main import create_app


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST") == "1" and os.getenv("YUKTI_RUNTIME_TEST_URL"),
            "Requires an explicitly disposable database and restricted runtime login")
class PostgreSQLOrderFlow(TestCase):
    def test_create_quote_confirm_and_allocate(self):
        def check(response, status=200):
            self.assertEqual(response.status_code, status, response.text)
            return response.json()

        base = "/api/v1"
        with patch.dict(os.environ, {"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            app = create_app()
        with TestClient(app) as client:
            check(client.get(base + "/ready"))
            check(client.get(base + "/orders"), 401)
            login = check(client.post(base + "/auth/login", json={
                "email": "coordinator@synthetic.invalid", "password": "yukti-demo"}))
            client.headers["Authorization"] = "Bearer " + login["token"]
            variant = check(client.get(base + "/product-profiles"))[0]
            version = variant["versions"][0]
            draft_input = {"customer": "SYNTHETIC integration test",
                           "deadline": str(date.today() + timedelta(days=10)), "items": [
                               {"variantId": variant["id"], "versionId": version["id"], "unit": version["unit"],
                                "quantity": 1, "offeredPrice": "10.00"}]}
            headers = {"Idempotency-Key": "integration-order-create"}
            draft = check(client.post(base + "/orders", json=draft_input, headers=headers), 201)
            self.assertEqual(draft, check(client.post(base + "/orders", json=draft_input, headers=headers), 201))
            check(client.post(base + "/orders", json={**draft_input, "customer": "Different"}, headers=headers), 409)
            path = base + "/orders/" + draft["id"]
            edit = {**draft_input, "customer": "SYNTHETIC edited order", "revision": draft["revision"]}
            headers = {"Idempotency-Key": "integration-order-edit"}
            edited = check(client.post(path + "/edit", json=edit, headers=headers))
            self.assertEqual(edited["customer"], edit["customer"])
            self.assertEqual(edited["revision"], draft["revision"] + 1)
            self.assertEqual(edited, check(client.post(path + "/edit", json=edit, headers=headers)))
            check(client.post(path + "/edit", json=edit, headers={"Idempotency-Key": "integration-stale-edit"}), 409)
            quote = check(client.post(path + "/evaluate", json={}))
            self.assertEqual(quote["items"][0]["floorCents"], 4625)
            headers = {"Idempotency-Key": "integration-order-confirm"}
            confirmation = {"revision": edited["revision"], "acknowledged": False, "reason": ""}
            check(client.post(path + "/confirm", json=confirmation, headers=headers), 409)
            confirmation.update(acknowledged=True, reason="Synthetic demonstration")
            confirmed = check(client.post(path + "/confirm", json=confirmation, headers=headers))
            self.assertEqual(confirmed["status"], "confirmed")
            self.assertEqual(confirmed, check(client.post(path + "/confirm", json=confirmation, headers=headers)))
            self.assertEqual(confirmed, check(client.get(path)))
            self.assertEqual(check(client.get(base + "/dashboard"))["materials"][0]["reserved"], 22.5)
            task = check(client.get(path + "/tasks"))[0]
            window = check(client.get(base + "/availability"))[0]
            self.assertFalse(check(client.get(base + "/members"))[0]["hasPhone"])
            suggestion = quote["suggestions"][0]
            allocation = {"orderId": draft["id"], "revision": confirmed["revision"], "availabilityId": window["id"],
                          "taskId": task["id"], "quantity": 1, "startsAt": suggestion["start"],
                          "endsAt": suggestion["end"], "agreement": "Synthetic verbal agreement"}
            headers = {"Idempotency-Key": "integration-order-allocation"}
            saved = check(client.post(base + "/work/allocations", json=allocation, headers=headers), 201)
            self.assertEqual(saved, check(client.post(base + "/work/allocations", json=allocation, headers=headers), 201))
            self.assertTrue(any(job["id"] == saved["id"] for job in check(client.get(base + "/work"))))
            other = check(client.get(base + "/orders/DEMO-2"))
            collision = {**allocation, "orderId": other["id"], "revision": other["revision"]}
            check(client.post(base + "/work/allocations", json=collision,
                              headers={"Idempotency-Key": "integration-conflict"}), 409)
            self.assertEqual(check(client.get(base + "/orders/DEMO-2")), other)
            oversized = {**draft_input, "items": [{**draft_input["items"][0], "quantity": 100}]}
            large = check(client.post(base + "/orders", json=oversized,
                                      headers={"Idempotency-Key": "integration-oversized"}), 201)
            large_path = base + "/orders/" + large["id"]
            check(client.post(large_path + "/confirm", json={**confirmation, "revision": large["revision"]},
                              headers={"Idempotency-Key": "integration-no-stock"}), 409)
            self.assertEqual(check(client.get(large_path))["status"], "draft")
            self.assertEqual(check(client.get(base + "/dashboard"))["materials"][0]["reserved"], 22.5)
            disruption = {"orderId": draft["id"], "type": "member_unavailable",
                          "details": "Synthetic absence", "affectedMemberId": window["memberId"]}
            headers = {"Idempotency-Key": "integration-disruption"}
            reported = check(client.post(base + "/disruptions", json=disruption, headers=headers), 201)
            self.assertEqual(reported, check(client.post(base + "/disruptions", json=disruption, headers=headers), 201))
            self.assertEqual(check(client.get(path))["revision"], saved["orderVersion"] + 1)
