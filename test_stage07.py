from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import sqlite3
import unittest

from fastapi.testclient import TestClient

from stage05_api import DEMO_PATH, create_app


class SetupTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "stage07.db"
        with closing(sqlite3.connect(DEMO_PATH.as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(self.path)) as destination:
                source.backup(destination)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        control = patch.dict(os.environ, {"YUKTIFLOW_SETUP_CODE": "synthetic-setup-only",
                                          "YUKTIFLOW_DEMO_PASSWORD": "synthetic-demo-only"})
        control.start()
        self.addCleanup(control.stop)
        self.client = TestClient(create_app(self.path))
        self.addCleanup(self.client.close)
        self.serial = 0

    def register(self, email="coordinator@setup.invalid"):
        result = self.client.post("/api/v1/auth/register", json={
            "email": email, "password": "synthetic-user-only", "setupCode": "synthetic-setup-only",
            "group": "Test SHG", "coordinator": "Synthetic Coordinator",
        })
        self.assertEqual(result.status_code, 201, result.text)
        return self.login(self.client, email)

    def login(self, client, email, password="synthetic-user-only"):
        result = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        self.assertEqual(result.status_code, 200, result.text)
        return {"Authorization": "Bearer " + result.json()["token"]}

    def post(self, path, body, auth, status=201):
        self.serial += 1
        result = self.client.post("/api/v1/setup/" + path, json=body,
                                  headers={**auth, "Idempotency-Key": f"test-key-{self.serial}"})
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    def member(self, auth):
        return self.post("members", {"name": "Synthetic home worker", "workMode": "home", "skills": ["Sewing"]}, auth)["id"]

    def test_registration_restart_and_isolation(self):
        denied = self.client.post("/api/v1/auth/register", json={
            "group": "Unauthorized", "coordinator": "Synthetic", "email": "denied@setup.invalid",
            "password": "synthetic-user-only", "setupCode": "wrong-code",
        })
        self.assertEqual(denied.status_code, 403)
        auth = self.register()
        stored = self.db.execute("SELECT password_hash FROM users WHERE email='coordinator@setup.invalid'").fetchone()[0]
        self.assertTrue(stored.startswith("stage07-pbkdf2$"))
        self.assertNotIn("synthetic-user-only", stored)
        member = self.member(auth)
        other = self.register("other@setup.invalid")
        self.assertEqual(self.client.get("/api/v1/setup", headers=other).json()["members"], [])
        self.post(f"members/{member}/deactivate", {}, other, 404)
        with TestClient(create_app(self.path)) as restarted:
            fresh = self.login(restarted, "coordinator@setup.invalid")
            self.assertEqual(restarted.get("/api/v1/setup", headers=fresh).json()["members"][0]["id"], member)

    def test_member_lifecycle_and_capacity(self):
        auth = self.register()
        member = self.member(auth)
        self.post(f"members/{member}/default-schedule", {"days": [0, 2], "startsAt": "09:00", "endsAt": "13:00"}, auth, 200)
        window = {"startsAt": "2026-12-11T09:00:00Z", "endsAt": "2026-12-11T13:00:00Z",
                  "hours": 4, "status": "confirmed", "source": "Synthetic phone-free visit"}
        aid = self.post(f"members/{member}/availability", window, auth)["id"]
        self.post(f"members/{member}/availability", window, auth, 409)
        self.post(f"members/{member}/availability/{aid}/cancel", {}, auth, 200)
        self.post(f"members/{member}", {"name": "Edited worker", "workMode": "hybrid", "skills": ["Packing"]}, auth, 200)
        self.post(f"members/{member}/deactivate", {}, auth, 200)
        row = self.client.get("/api/v1/setup", headers=auth).json()["members"][0]
        self.assertEqual(row["name"], "Edited worker")
        self.assertIsNone(row["phone"])
        self.assertEqual(row["workMode"], "hybrid")
        self.assertEqual(row["skills"], ["Packing"])
        self.assertFalse(row["active"])
        self.assertEqual(row["schedule"]["days"], [0, 2])
        self.assertEqual(row["windows"][0]["status"], "cancelled")
        self.assertTrue(row["windows"][0]["source"])

    def test_product_versions_and_materials(self):
        auth = self.register()
        other = self.register("other@setup.invalid")
        material = self.post("materials", {"name": "Synthetic cloth", "category": "Fabric", "unit": "m"}, auth)["id"]
        foreign = self.post("materials", {"name": "Other cloth", "category": "Fabric", "unit": "m"}, other)["id"]
        product = self.post("products", {"name": "Synthetic tote", "category": "Bags"}, auth)["id"]
        allowed = self.post("attributes", {"name": "Design", "keys": ["size", "colour", "design"]}, auth)["id"]
        variant = self.post(f"products/{product}/variants",
                            {"name": "Blue", "attributeSetId": allowed, "attributes": {"size": "M", "colour": "blue", "design": "stripe"}}, auth)["id"]
        version = {"unit": "piece", "targetMargin": 20, "task": "Sew", "hoursPerUnit": 0.25,
                   "payMethod": "unit", "payRate": 15, "bom": [{"materialId": material, "quantity": 0.5, "unitCost": 50}]}
        self.post(f"variants/{variant}/versions", {**version, "bom": [{"materialId": foreign, "quantity": 0.5, "unitCost": 50}]}, auth, 404)
        first = self.post(f"variants/{variant}/versions", version, auth)["id"]
        self.post(f"versions/{first}/publish", {}, auth, 200)
        second = self.post(f"variants/{variant}/versions", {**version, "payRate": 20}, auth)["id"]
        self.post(f"versions/{second}/publish", {}, auth, 200)
        self.assertEqual(self.db.execute("SELECT default_pay_rate FROM product_tasks WHERE product_version_id=?", (first,)).fetchone()[0], 15)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE product_tasks SET default_pay_rate=25 WHERE product_version_id=?", (first,))
        self.db.rollback()
        data = self.client.get("/api/v1/setup", headers=auth).json()
        self.assertEqual(data["variants"][-1]["attributes"], {"size": "M", "colour": "blue", "design": "stripe"})
        profiles = self.client.get("/api/v1/product-profiles", headers=auth).json()
        self.assertEqual(len(profiles[0]["versions"]), 2)
        self.assertEqual(data["materials"][0]["physical"], 0)
        self.assertEqual(self.client.post("/api/v1/setup/materials/receipt", headers=auth, json={}).status_code, 404)

    def test_expected_stock_excluded_and_reservations_retained(self):
        auth = self.login(self.client, "demo@synthetic.invalid", "synthetic-demo-only")
        material = next(row for row in self.client.get("/api/v1/setup", headers=auth).json()["materials"] if row["id"] == "1")
        self.assertGreater(material["incoming"], 0)
        self.assertGreater(material["reserved"], 0)
        verified = self.db.execute("""
            SELECT sum(balance) FROM v_lot_balance
            WHERE material_id=1 AND status='verified' AND unixepoch(available_at)<=unixepoch('now')
        """).fetchone()[0]
        self.assertEqual(material["physical"], verified)
        self.assertEqual(self.client.post("/api/v1/setup/materials/issue", headers=auth, json={}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
