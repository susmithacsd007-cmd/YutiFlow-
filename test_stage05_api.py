import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from seed_stage05 import FIXTURE_NOTE, prepare
from sqlite_database import configure_connection
from stage05_api import DEMO_PATH, create_app


class Stage05Tests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "mentor-test.db"
        with sqlite3.connect(DEMO_PATH.as_uri() + "?mode=ro", uri=True) as source, sqlite3.connect(self.path) as copy:
            source.backup(copy)
        source.close()
        copy.close()
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        configure_connection(self.db)
        prepare(self.db)
        self.start = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
        self.end = self.start + timedelta(hours=8)
        self.deadline = (self.start + timedelta(days=2)).date().isoformat()
        self.db.execute("""
            UPDATE member_availability SET start_at=?,end_at=? WHERE member_id=2
        """, (self.start.isoformat(), self.end.isoformat()))
        self.db.commit()
        self.version, self.variant = self.db.execute(
            "SELECT id,variant_id FROM product_versions WHERE change_note=?", (FIXTURE_NOTE,)
        ).fetchone()
        self.password = "synthetic-test-pass"
        env = patch.dict(os.environ, {"YUKTIFLOW_DEMO_PASSWORD": self.password})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(create_app(self.path))
        self.addCleanup(self.client.close)
        self.headers = self.sign_in(self.client)

    def sign_in(self, client):
        result = client.post("/api/v1/auth/login", json={"email": "demo@synthetic.invalid", "password": self.password})
        self.assertEqual(result.status_code, 200, result.text)
        return {"Authorization": "Bearer " + result.json()["token"]}

    def get(self, path, client=None, headers=None):
        return (client or self.client).get("/api/v1" + path, headers=self.headers if headers is None else headers)

    def post(self, path, body=None, key=None):
        headers = self.headers | ({"Idempotency-Key": key} if key else {})
        return self.client.post("/api/v1" + path, headers=headers, json=body)

    def input(self, quantity=2, price="40.00", lines=1):
        return {"customer": "SYNTHETIC Integration Test", "deadline": self.deadline, "items": [
            {"versionId": str(self.version), "variantId": str(self.variant), "quantity": quantity,
             "unit": "piece", "offeredPrice": price}
        ] * lines}

    def draft(self, key="draft-key-001", **kwargs):
        response = self.post("/orders", self.input(**kwargs), key)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def test_health_auth_and_db_reads(self):
        self.assertEqual(self.get("/health").json(), {"database": "sqlite", "schemaVersion": 2, "foreignKeys": True, "synthetic": True})
        self.assertEqual(self.get("/dashboard", headers={}).status_code, 401)
        self.assertEqual(self.get("/auth/me").json()["name"], "SYNTHETIC Coordinator")
        self.assertEqual(self.get("/dashboard").json()["registeredMembers"],
                         self.db.execute("SELECT count(*) FROM members WHERE shg_id=1").fetchone()[0])
        self.assertTrue(any(member["hasPhone"] == 0 for member in self.get("/members").json()))
        self.assertTrue(self.get("/availability").json())
        catalog = self.get("/product-profiles").json()
        self.assertTrue(any(version["id"] == str(self.version) for variant in catalog for version in variant["versions"]))
        self.assertEqual(self.post("/auth/logout", {}).status_code, 200)
        self.assertEqual(self.get("/orders").status_code, 401)

    def test_persistence_price_acknowledgment_and_replay(self):
        oid = self.draft()
        self.assertEqual(self.draft(), oid)
        self.assertEqual(self.post("/orders", self.input(quantity=3), "draft-key-001").status_code, 409)
        value = self.post(f"/orders/{oid}/evaluate").json()
        self.assertEqual(value["items"][0]["costCents"], 3700)
        self.assertEqual(value["items"][0]["floorCents"], 4625)
        self.assertTrue(value["feasible"])
        self.assertEqual(self.post(f"/orders/{oid}/confirm", {"revision": 1, "acknowledged": False, "reason": ""}, "confirm-001").status_code, 422)
        payload = {"revision": 1, "acknowledged": True, "reason": "Synthetic acknowledgment"}
        accepted = self.post(f"/orders/{oid}/confirm", payload, "confirm-001")
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["status"], "confirmed")
        with TestClient(create_app(self.path)) as restarted:
            self.assertEqual(self.get(f"/orders/{oid}", restarted).status_code, 401)
            self.assertEqual(self.get(f"/orders/{oid}", restarted, self.sign_in(restarted)).json(), accepted.json())
        self.assertEqual(self.post(f"/orders/{oid}/confirm", payload, "confirm-001").json(), accepted.json())
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM material_reservations WHERE order_id=(SELECT id FROM orders WHERE order_no=?)", (oid,)).fetchone()[0], 1)

    def test_invalid_quantities_and_unsupported_multi_item_confirmation(self):
        for quantity in [0, -1, 1.5, "2"]:
            self.assertEqual(self.post("/orders", self.input(quantity=quantity), "invalid-key").status_code, 422)
        oid = self.draft(lines=2)
        self.assertEqual(len(self.get(f"/orders/{oid}").json()["items"]), 2)
        response = self.post(f"/orders/{oid}/confirm", {"revision": 1, "acknowledged": True, "reason": "synthetic"}, "multi-001")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "multi_item_unavailable")

    def test_competing_stock_reservations(self):
        # Make the material-lot cutoff independent of the wall clock so existing synthetic stock is always counted.
        self.db.execute("UPDATE material_lots SET available_at='2099-01-01T00:00:00Z' WHERE supplier_name IS NULL AND status='verified'")
        self.db.commit()
        first = self.draft("concurrent-draft-1", quantity=20, price="60")
        second = self.draft("concurrent-draft-2", quantity=20, price="60")
        def submit(oid):
            return self.post(f"/orders/{oid}/confirm", {"revision": 1, "acknowledged": False, "reason": ""}, f"confirm-{oid}").status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertCountEqual(list(executor.map(submit, [first, second])), [200, 409])

    def test_confirmed_order_allocation_and_manual_disruption(self):
        oid = self.draft(price="60")
        self.assertEqual(self.post(f"/orders/{oid}/confirm", {"revision": 1, "acknowledged": False, "reason": ""}, "alloc-confirm-1").status_code, 200)
        tasks = self.get(f"/orders/{oid}/tasks").json()
        slot = next(row for row in self.get("/availability").json() if row["memberId"] == 2)
        body = {"orderId": oid, "revision": 2, "taskId": tasks[0]["id"], "availabilityId": slot["id"],
                "quantity": 2, "startsAt": self.start.isoformat(),
                "endsAt": (self.start + timedelta(hours=1)).isoformat(), "agreement": "Synthetic member agreed"}
        result = self.post("/work/allocations", body, "allocate-001")
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(self.post("/work/allocations", body, "allocate-001").json(), result.json())
        self.assertEqual(self.post("/work/allocations", body, "allocate-002").status_code, 409)
        self.assertTrue(any(row["id"] == result.json()["id"] for row in self.get("/work").json()))
        event = self.post("/disruptions", {"orderId": oid, "type": "material_delay", "details": "Synthetic supplier delay"}, "disruption-1")
        self.assertEqual(event.status_code, 201, event.text)
        self.assertTrue(any(row["detail"] == "Synthetic supplier delay" for row in self.get("/dashboard").json()["alerts"]))
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
