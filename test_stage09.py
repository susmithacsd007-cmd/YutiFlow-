from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from migrate_stage09 import migrate
from stage05_api import DEMO_PATH, create_app


class SettlementTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settlement.db"
        source_path = DEMO_PATH.with_name("yuktiflow-stage08.db")
        with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(self.path)) as target:
                source.backup(target)
                migrate(target)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.client = TestClient(create_app(self.path))
        self.addCleanup(self.client.close)
        env = patch.dict(os.environ, {"YUKTIFLOW_DEMO_PASSWORD": "synthetic-settlement-test",
                                     "YUKTIFLOW_SETUP_CODE": "synthetic-setup-test"})
        env.start()
        self.addCleanup(env.stop)
        self.key = 0
        self.auth = self.login(self.client)
        self.post("/production/1", {"batch": "SYNTHETIC-009", "stage": "combined", "quantity": 4,
                                    "accepted": 2, "rejected": 1, "rework": 1, "reason": "Synthetic defect"}, 201)

    def login(self, client, email="demo@synthetic.invalid", password="synthetic-settlement-test"):
        result = client.post("/api/v1/auth/login", json={"email": email, "password": password})
        self.assertEqual(result.status_code, 200, result.text)
        return {"Authorization": "Bearer " + result.json()["token"]}

    def post(self, path, body, code=200, key=None, auth=None):
        self.key += 1
        response = self.client.post("/api/v1"+path, json=body, headers={
            **(self.auth if auth is None else auth), "Idempotency-Key": key or f"test-request-{self.key}"})
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def view(self, client=None, auth=None):
        return (client or self.client).get("/api/v1/orders/DEMO-1/earnings", headers=self.auth if auth is None else auth)

    def revision(self):
        return self.post("/orders/DEMO-1/settlements", {}, 201)["id"]

    @staticmethod
    def meeting(**extra):
        return {"meetingDate": datetime.now(UTC).date().isoformat(), "attendance": 2, "resolution": "SYNTHETIC resolution",
                "evidence": "SYNTHETIC minutes explicitly approve the revision", "confirmed": True, **extra}

    @staticmethod
    def payment(amount=100, kind="payment", reference="SYNTHETIC-REF-1"):
        return {"memberId": 1, "amountCents": amount, "kind": kind, "method": "cash", "reference": reference}

    def review(self, revision, status, code=201):
        return self.post(f"/settlements/{revision}/reviews", {"memberId": 1, "status": status, "source": "verbal",
                                                             "note": "SYNTHETIC assisted conversation"}, code)

    def approved(self):
        revision = self.revision()
        self.review(revision, "agreed")
        self.post(f"/settlements/{revision}/approve", self.meeting())
        return revision

    def test_accepted_earnings_and_rework_no_double_count(self):
        statement = self.view().json()["statements"][0]
        self.assertEqual(statement["eligibleCents"], 2400)
        self.assertEqual(statement["lines"][0]["rate"], "12")
        self.assertEqual(self.db.execute("SELECT phone FROM members WHERE id=1").fetchone(), (None,))
        self.post("/production/1", {"batch": "SYNTHETIC-009", "stage": "rework", "quantity": 1}, 201)
        self.post("/production/1", {"batch": "SYNTHETIC-009", "stage": "reinspect", "quantity": 1, "accepted": 1}, 201)
        self.post("/production/1", {"batch": "SYNTHETIC-009", "stage": "reinspect", "quantity": 1, "accepted": 1}, 409)
        self.assertEqual(self.view().json()["statements"][0]["eligibleCents"], 3600)

    def test_assisted_dispute_approval_and_stale_revision(self):
        revision = self.revision()
        self.assertEqual(self.post(f"/settlements/{revision}/payments", self.payment(), 409)["detail"]["code"], "approval_required")
        self.review(revision, "reviewed")
        self.review(revision, "objected")
        self.review(revision, "agreed", 409)
        self.post(f"/settlements/{revision}/approve", self.meeting(), 409)
        self.review(revision, "resolved")
        self.review(revision, "agreed")
        self.post(f"/settlements/{revision}/approve", self.meeting(attendance=1), 422)
        self.post(f"/settlements/{revision}/approve", self.meeting(confirmed=False), 422)
        self.post(f"/settlements/{revision}/approve", self.meeting())
        self.post("/production/1", {"batch": "SYNTHETIC-NEXT", "stage": "combined", "quantity": 1, "accepted": 1}, 201)
        self.assertEqual(self.post(f"/settlements/{revision}/payments", self.payment(), 409)["detail"]["code"], "stale_settlement")
        next_revision = self.revision()
        data = self.view().json()
        self.assertNotEqual(revision, next_revision)
        self.assertTrue(data["revisions"][1]["approvedAt"])
        self.assertEqual(data["revisions"][1]["statements"][0]["eligibleCents"], 2400)
        self.assertEqual(data["revisions"][0]["statements"][0]["eligibleCents"], 3600)

    def test_advances_payments_duplicate_reversal_and_restart(self):
        self.db.execute("""
            INSERT INTO payments(shg_id,order_id,party,member_id,kind,amount,reference,paid_at)
            VALUES(1,1,'member',1,'advance',4,'SYNTHETIC-LEGACY',strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        """)
        self.db.commit()
        revision = self.approved()
        path = f"/settlements/{revision}/payments"
        body = self.payment(500)
        pay = self.post(path, body, 201, key="payment-replay")
        self.assertEqual(self.post(path, body, 201, key="payment-replay"), pay)
        self.post(path, self.payment(600), 409, key="payment-replay")
        self.post(path, self.payment(500, reference="synthetic-ref-1"), 409)
        self.post(path, self.payment(1600, reference="SYNTHETIC-OVER"), 409)
        totals = self.view().json()["statements"][0]
        self.assertEqual((totals["advanceCents"], totals["paidCents"], totals["pendingCents"]), (400, 500, 1500))
        reversal = f'/payments/{pay["id"]}/reverse'
        self.post(reversal, {"reason": "Synthetic duplicate entry correction"})
        self.post(reversal, {"reason": "Synthetic duplicate entry correction"}, 409)
        with TestClient(create_app(self.path)) as restarted:
            result = self.view(restarted, self.login(restarted)).json()
            self.assertEqual(result["statements"][0]["pendingCents"], 2000)
            self.assertTrue(result["payments"][-1]["voidedAt"])
            self.assertEqual(result["payments"][-1]["settlementId"], revision)

    def test_concurrency_and_atomic_rollback(self):
        revision = self.approved()
        path = f"/api/v1/settlements/{revision}/payments"
        self.db.executescript("""
            CREATE TRIGGER fail_payment_audit BEFORE INSERT ON audit_events WHEN NEW.action='payment.recorded'
            BEGIN SELECT RAISE(ABORT,'test rollback'); END;
        """)
        self.post(path[7:], self.payment(1500), 409)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM payments WHERE settlement_id=?", (revision,)).fetchone()[0], 0)
        self.db.execute("DROP TRIGGER fail_payment_audit")
        self.db.commit()
        def record(n):
            return self.client.post(path, json=self.payment(1500, reference=f"SYNTHETIC-C-{n}"),
                                    headers={**self.auth, "Idempotency-Key": f"concurrent-{n}"}).status_code
        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertCountEqual(list(workers.map(record, [1, 2])), [201, 409])
        self.assertEqual(self.view().json()["statements"][0]["pendingCents"], 900)

    def test_cross_shg_and_unsupported_compensation(self):
        revision = self.approved()
        response = self.client.post("/api/v1/auth/register", json={"group": "Synthetic Other", "coordinator": "Synthetic",
            "email": "other@settlement.invalid", "password": "synthetic-other-test", "setupCode": "synthetic-setup-test"})
        self.assertEqual(response.status_code, 201, response.text)
        other = self.login(self.client, "other@settlement.invalid", "synthetic-other-test")
        self.assertEqual(self.view(auth=other).status_code, 404)
        self.post(f"/settlements/{revision}/payments", self.payment(), 404, auth=other)
        self.db.execute("UPDATE work_allocations SET pay_method='hour' WHERE id=1")
        self.db.commit()
        self.assertEqual(self.view().json()["unsupported"], [{"allocationId": 1, "method": "hour"}])
        self.post("/orders/DEMO-1/settlements", {}, 409)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])


if __name__ == "__main__":
    unittest.main()
