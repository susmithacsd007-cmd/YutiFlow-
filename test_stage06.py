from contextlib import closing
from datetime import UTC, datetime, timedelta
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from fastapi.testclient import TestClient

import stage06_agent
from stage05_api import DEMO_PATH, create_app


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "recovery-test.db"
        with closing(sqlite3.connect(DEMO_PATH.as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(self.path)) as copy:
                source.backup(copy)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.client = TestClient(create_app(self.path))
        self.addCleanup(self.client.close)
        env = patch.dict(os.environ, {"YUKTIFLOW_DEMO_PASSWORD": "synthetic-testing-only",
                                     "LYZR_API_KEY": "fixture", "LYZR_AGENT_ID": "fixture",
                                     "LYZR_USER_ID": "fixture"})
        env.start()
        self.addCleanup(env.stop)
        stage06_agent._usage.update(day="", requests=0)
        token = self.client.post("/api/v1/auth/login", json={
            "email": "demo@synthetic.invalid", "password": "synthetic-testing-only",
        }).json()["token"]
        self.auth = {"Authorization": "Bearer " + token}
        self.due = (datetime.now(UTC) + timedelta(days=30)).replace(microsecond=0).isoformat()

    def post(self, path, body, key=None):
        headers = self.auth | ({"Idempotency-Key": key} if key else {})
        return self.client.post("/api/v1" + path, json=body, headers=headers)

    def compare(self):
        response = self.post("/orders/DEMO-1/simulate", {"disruptionId": 1, "proposedDueAt": self.due}, "simulate-001")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_provider_contract_and_different_tool_selections(self):
        cases = [
            ("Fabric delayed on DEMO-1. Update demo@example.invalid",
             {"orderId": "DEMO-1", "type": "material_delay", "tools": ["get_resource_state", "simulate_recovery"]}),
            ("Member unavailable on DEMO-2",
             {"orderId": "DEMO-2", "type": "member_unavailable", "tools": ["get_order_state", "get_affected_orders"]}),
        ]
        for message, output in cases:
            payload = io.BytesIO(json.dumps({"response": json.dumps(output)}).encode())
            with patch("stage06_agent.urlopen", return_value=payload) as transport:
                response = self.post("/events/preview", {"message": message})
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertEqual(body["draft"]["orderId"], output["orderId"])
            self.assertEqual(set(body["investigation"]), set(output["tools"]))
            self.assertEqual(len(body["traces"]), 2)
            request = transport.call_args.args[0]
            self.assertEqual(request.full_url, stage06_agent.URL)
            self.assertNotIn("demo@example.invalid", request.data.decode())

    def test_clarification_unauthorized_and_invalid_tool(self):
        self.assertEqual(self.client.post("/api/v1/events/preview", json={"message": "DEMO-1"}).status_code, 401)
        response_object = {"orderId": "DEMO-2", "type": "other", "tools": ["get_order_state"]}
        with patch("stage06_agent.urlopen", return_value=io.BytesIO(json.dumps({"response": json.dumps(response_object)}).encode())):
            response = self.post("/ai/chat", {"message": "Something changed without an order"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["investigation"], {})
        self.assertTrue(response.json()["questions"])
        response_object["tools"] = ["approve_recovery_plan"]
        with patch("stage06_agent.urlopen", return_value=io.BytesIO(json.dumps({"response": json.dumps(response_object)}).encode())):
            self.assertEqual(self.post("/events/preview", {"message": "DEMO-2"}).status_code, 502)
        self.assertEqual(self.post("/orders/DEMO-2/simulate", {"disruptionId": 1, "proposedDueAt": self.due}, "wrong-order").status_code, 404)

    def test_timeout_manual_fallback(self):
        with patch("stage06_agent.urlopen", side_effect=URLError(TimeoutError())):
            self.assertEqual(self.post("/events/preview", {"message": "DEMO-1 delayed"}).status_code, 503)
        result = self.post("/disruptions", {"orderId": "DEMO-1", "type": "material_delay", "details": "SYNTHETIC fallback",
                                            "affectedMaterialId": 1}, "fallback-001")
        self.assertEqual(result.status_code, 201, result.text)

    def test_validation_stale_resource_and_agreement(self):
        plan = self.compare()
        self.assertEqual(set(plan["affectedOrders"]), {"DEMO-1", "DEMO-2"})
        self.assertIsNone(plan["onTimeQuantity"])
        path = f'/recovery-plans/{plan["planId"]}'
        candidate = {"candidateId": plan["candidateId"]}
        approval = {**candidate, "revision": plan["order"]["revision"], "confirmed": True, "customerAgreement": " "}
        self.assertTrue(self.post(path + "/validate", candidate).json()["current"])
        self.assertEqual(self.post(path + "/approve", approval, "approval-001").status_code, 422)
        self.db.execute("UPDATE material_lots SET notes='synthetic change' WHERE id=1")
        self.db.commit()
        self.assertFalse(self.post(path + "/validate", candidate).json()["current"])
        approval["customerAgreement"] = "SYNTHETIC customer agreement"
        self.assertEqual(self.post(path + "/approve", approval, "approval-001").status_code, 409)

    def test_approve_persist_and_replay(self):
        plan = self.compare()
        self.assertEqual(self.compare()["planId"], plan["planId"])
        path = f'/recovery-plans/{plan["planId"]}/approve'
        approval = {"candidateId": plan["candidateId"], "revision": plan["order"]["revision"],
                    "confirmed": True, "customerAgreement": "SYNTHETIC call confirmed"}
        result = self.post(path, approval, "approval-001")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.post(path, approval, "approval-001").json(), result.json())
        self.assertEqual(self.post(path, {**approval, "customerAgreement": "changed"}, "approval-001").status_code, 409)
        self.assertEqual(self.post(path, approval, "approval-002").status_code, 409)
        due = self.db.execute("SELECT due_at FROM orders WHERE order_no='DEMO-1'").fetchone()[0]
        self.assertEqual(due, self.due)
        events = self.db.execute("SELECT new_values FROM audit_events WHERE action='recovery_plan.approved'").fetchall()
        self.assertEqual(len(events), 1)
        self.assertEqual(json.loads(events[0][0])["customer_agreement"], approval["customerAgreement"])


if __name__ == "__main__":
    unittest.main()
