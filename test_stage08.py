from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from migrate_stage08 import migrate
from stage05_api import DEMO_PATH, create_app


class ProductionTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "synthetic.db"
        with closing(sqlite3.connect(DEMO_PATH.as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(self.path)) as target:
                source.backup(target)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.execute("""INSERT INTO production_events(id,allocation_id,reported_qty,accepted_qty,rejected_qty,rework_qty)
                           VALUES(500,1,1,1,0,0)""")
        self.db.commit()
        migrate(self.db)
        self.client = TestClient(create_app(self.path))
        self.addCleanup(self.client.close)
        env = patch.dict(os.environ, {"YUKTIFLOW_DEMO_PASSWORD": "synthetic-test-only"})
        env.start()
        self.addCleanup(env.stop)
        self.auth = self.login(self.client)
        self.serial = 0

    def login(self, client):
        result = client.post("/api/v1/auth/login", json={
            "email": "demo@synthetic.invalid", "password": "synthetic-test-only",
        })
        self.assertEqual(result.status_code, 200, result.text)
        return {"Authorization": "Bearer " + result.json()["token"]}

    def post(self, path, body, status=201, key=None):
        self.serial += 1
        result = self.client.post("/api/v1" + path, json=body,
                                  headers={**self.auth, "Idempotency-Key": key or f"batch-test-{self.serial}"})
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    def batch(self, stage, quantity=0, status=201, key=None, **kwargs):
        return self.post("/production/1", {"batch": "SYNTHETIC-B1", "stage": stage, "quantity": quantity, **kwargs}, status, key)

    def test_stages_rework_reversal_and_history(self):
        report = self.batch("report", 4, key="report-same-key")
        self.assertEqual(self.batch("report", 4, key="report-same-key"), report)
        self.batch("report", 5, status=409, key="report-same-key")
        self.assertEqual(report["received"], 0)
        dashboard = self.client.get("/api/v1/dashboard", headers=self.auth).json()
        self.assertEqual(dashboard["pendingHandovers"], 1)
        self.batch("inspect", 1, status=409, accepted=1)
        self.batch("receive", 5, status=409)
        self.batch("receive", 4)
        self.batch("inspect", 4, status=422, accepted=2, rejected=1, rework=1)
        first = self.batch("inspect", 4, accepted=2, rejected=1, rework=1, reason="SYNTHETIC defect")
        self.assertEqual(first["reworkPending"], 1)
        self.batch("reinspect", 1, status=409, accepted=1)
        self.batch("rework", 1)
        final = self.batch("reinspect", 1, accepted=1)
        self.assertEqual(final["accepted"], 3)
        self.batch("reinspect", 1, status=409, accepted=1)
        self.assertEqual(self.db.execute("SELECT accepted_qty FROM v_order_accepted WHERE order_id=1").fetchone(), (4,))
        self.batch("reverse", reason="SYNTHETIC wrong inspection entry")
        self.assertEqual(self.db.execute("SELECT accepted_qty FROM v_order_accepted WHERE order_id=1").fetchone(), (3,))
        self.assertEqual(self.db.execute("SELECT id FROM production_events WHERE id=500").fetchone(), (500,))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM production_batch_updates WHERE stage='reverse'").fetchone(), (1,))

    def test_combined_rollback_authorization_and_restart(self):
        self.assertEqual(self.client.get("/api/v1/production").status_code, 401)
        self.post("/production/999999", {"batch": "SYNTHETIC", "stage": "report", "quantity": 1}, 404)
        self.batch("combined", 100000, status=409, accepted=100000)
        self.batch("report", 0, status=422)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM production_batch_updates").fetchone(), (0,))
        self.assertEqual(self.batch("combined", 2, accepted=2)["accepted"], 2)
        self.batch("confirm")
        with TestClient(create_app(self.path)) as restarted:
            rows = restarted.get("/api/v1/production", headers=self.login(restarted)).json()
            self.assertEqual(rows[0]["accepted"], 2)
            self.assertEqual(rows[0]["legacyAccepted"], 1)
            self.assertTrue(rows[0]["lastConfirmed"])

    def test_risks_and_recovery_invalidation(self):
        self.db.execute("UPDATE production_events SET recorded_at='2020-01-01T00:00:00Z' WHERE id=500")
        self.db.commit()
        risks = self.client.get("/api/v1/risks", headers=self.auth).json()
        self.assertTrue(any(row["category"] == "Information needs confirmation" and "Missing reports" in row["detail"] for row in risks))
        due = (datetime.now(UTC)+timedelta(days=30)).isoformat()
        plan = self.post("/orders/DEMO-1/simulate", {"disruptionId": 1, "proposedDueAt": due}, 200)
        self.batch("report", 1)
        result = self.post(f'/recovery-plans/{plan["planId"]}/validate', {"candidateId": plan["candidateId"]}, 200)
        self.assertFalse(result["current"])

    def test_receipt_concurrency_and_reservation_protection(self):
        lot = self.client.get("/api/v1/materials/expected", headers=self.auth).json()[0]
        before = self.db.execute("SELECT COUNT(*),SUM(qty_reserved) FROM material_reservations").fetchone()
        def receive(i):
            return self.client.post(f'/api/v1/materials/expected/{lot["id"]}/receive',
                                    headers={**self.auth, "Idempotency-Key": f"receipt-{i:03}"}).status_code
        with ThreadPoolExecutor(max_workers=2) as threads:
            self.assertCountEqual(list(threads.map(receive, (1, 2))), [201,409])
        row = self.db.execute("SELECT status,qty_received,qty_expected FROM material_lots WHERE id=?", (lot["id"],)).fetchone()
        self.assertEqual(row, ("verified", lot["quantity"], lot["quantity"]))
        self.assertEqual(self.db.execute("SELECT COUNT(*),SUM(qty_reserved) FROM material_reservations").fetchone(), before)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM audit_events WHERE action='material.received'").fetchone(), (1,))
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
