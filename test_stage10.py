from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sqlite3

from fastapi.testclient import TestClient

from migrate_stage10 import SOURCE, copy_database
from stage05_api import create_app


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "release.db"
        copy_database(SOURCE, self.path, upgrade=True)
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        env = patch.dict(os.environ, {"YUKTIFLOW_DEMO_PASSWORD":"synthetic-release-password",
                                     "YUKTIFLOW_SETUP_CODE":"synthetic-release-setup"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(create_app(self.path))
        self.addCleanup(self.client.close)
        self.serial = 0
        self.auth = self.login()
        self.start = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
        self.deadline = (self.start + timedelta(days=3)).date().isoformat()
        self.today = datetime.now(UTC).date().isoformat()

    def login(self, email="demo@synthetic.invalid"):
        response = self.client.post("/api/v1/auth/login", json={"email":email,"password":"synthetic-release-password"})
        self.assertEqual(response.status_code,200,response.text)
        return {"Authorization":"Bearer "+response.json()["token"]}

    def post(self, path, body, code=200, key=None):
        self.serial += 1
        response = self.client.post("/api/v1"+path, json=body, headers={
            **self.auth,"Idempotency-Key":key or f"synthetic-release-{self.serial}"})
        self.assertEqual(response.status_code,code,response.text)
        return response.json()

    def get(self, path, code=200):
        response = self.client.get("/api/v1"+path, headers=self.auth)
        self.assertEqual(response.status_code,code,response.text)
        return response.json()

    def register(self):
        response = self.client.post("/api/v1/auth/register", json={"group":"Synthetic release walkthrough",
            "coordinator":"Synthetic coordinator","email":"release@synthetic.invalid","password":"synthetic-release-password",
            "setupCode":"synthetic-release-setup"})
        self.assertEqual(response.status_code,201,response.text)
        self.auth=self.login("release@synthetic.invalid")

    def test_end_to_end_synthetic_order(self):
        self.register()
        mid = self.post("/setup/members", {"name":"Synthetic home worker","workMode":"home","skills":["Sewing"]},201)["id"]
        availability = self.post(f"/setup/members/{mid}/availability", {"startsAt":self.start.isoformat(),
            "endsAt":(self.start+timedelta(hours=8)).isoformat(),"hours":6,"status":"confirmed","source":"Synthetic assisted call"},201)["id"]
        cloth = self.post("/setup/materials", {"name":"Synthetic cloth","category":"Textiles","unit":"m"},201)["id"]
        stock = self.post("/inventory/unexpected", {"materialId":cloth,"quantity":"20","unitCost":"40","supplier":"Synthetic"},201)["id"]
        product = self.post("/setup/products", {"name":"Synthetic tote","category":"Bags"},201)["id"]
        attributes = self.post("/setup/attributes", {"name":"Bag traits","keys":["size","colour"]},201)["id"]
        blue = self.post(f"/setup/products/{product}/variants", {"name":"Blue medium","attributeSetId":attributes,
                         "attributes":{"size":"medium","colour":"blue"}},201)["id"]
        self.post(f"/setup/products/{product}/variants", {"name":"Red large","attributeSetId":attributes,
                  "attributes":{"size":"large","colour":"red"}},201)
        version = self.post(f"/setup/variants/{blue}/versions", {"unit":"piece","targetMargin":20,"task":"Sew",
            "hoursPerUnit":0.25,"payMethod":"unit","payRate":12,"bom":[{"materialId":cloth,"quantity":0.5,"unitCost":40}]},201)["id"]
        self.post(f"/setup/versions/{version}/publish", {})
        draft = {"customer":"Synthetic buyer","deadline":self.deadline,
                 "items":[{"variantId":str(blue),"versionId":str(version),"quantity":4,"unit":"piece","offeredPrice":"45.00"}]}
        order = self.post("/orders",draft,201)["id"]
        order_path = f"/orders/{order}"
        quote = self.post(order_path+"/evaluate",{})
        self.assertTrue(quote["feasible"])
        self.assertEqual(quote["items"][0]["costCents"],3200)
        confirmed = self.post(order_path+"/confirm",{"revision":1,"acknowledged":False,"reason":""})
        task = self.get(order_path+"/tasks")[0]["id"]
        allocation = self.post("/work/allocations", {"orderId":order,"revision":confirmed["revision"],"availabilityId":availability,
            "taskId":task,"quantity":4,"startsAt":self.start.isoformat(),"endsAt":(self.start+timedelta(hours=1)).isoformat(),
            "agreement":"Synthetic member agreed"},201)["id"]
        reservation = self.get("/inventory")["reservations"][0]["id"]
        custody = f"/inventory/allocations/{allocation}"
        base = {"lotId":stock,"reservationId":reservation}
        self.post(custody,{**base,"action":"issue","quantity":"2.001"},409)
        self.post(custody,{**base,"action":"issue","quantity":"2"},201)
        self.assertEqual(self.get("/inventory")["lots"][0]["balance"],20)
        self.post(custody,{**base,"action":"consume","quantity":"3"},409)
        self.post(custody,{**base,"action":"return","quantity":"0.5"},201)
        self.post(custody,{**base,"action":"consume","quantity":"1.5"},201)
        self.assertEqual(self.get("/inventory")["lots"][0]["balance"],18.5)
        self.assertEqual(self.get("/inventory")["lots"][0]["held"],0)
        self.post(f"/inventory/lots/{stock}/correct", {"delta":"-18.1","reason":"Synthetic correction"},409)
        self.post(f"/inventory/lots/{stock}/correct", {"delta":"-0.5","reason":"Synthetic correction"},201)

        stage=f"/production/{allocation}"
        self.post(stage,{"batch":"RELEASE-B1","stage":"report","quantity":4},201)
        self.post(stage,{"batch":"RELEASE-B1","stage":"receive","quantity":4},201)
        self.post(stage,{"batch":"RELEASE-B1","stage":"inspect","quantity":4,"accepted":3,"rework":1,"reason":"Synthetic rework"},201)
        self.post(stage,{"batch":"RELEASE-B1","stage":"rework","quantity":1},201)
        self.post(stage,{"batch":"RELEASE-B1","stage":"reinspect","quantity":1,"accepted":1},201)
        disruption=self.post("/disruptions",{"orderId":order,"type":"member_unavailable","affectedMemberId":mid,"details":"Synthetic missed slot"},201)
        plan=self.post(order_path+"/simulate",{"disruptionId":int(disruption["id"]),
            "proposedDueAt":(self.start+timedelta(days=5)).isoformat()})
        self.post(f'/recovery-plans/{plan["planId"]}/approve',{"candidateId":plan["candidateId"],
            "revision":plan["order"]["revision"],"confirmed":True,"customerAgreement":"Synthetic recorded agreement"})
        current=self.get(order_path+"/fulfilment")["revision"]
        self.post(order_path+"/dispatch",{"revision":current,"quantity":5,"dispatchedOn":self.today,"reference":"SYN-OVER"},409)
        first=self.post(order_path+"/dispatch",{"revision":current,"quantity":2,"dispatchedOn":self.today,"reference":"SYN-ONE"},201)
        self.post(order_path+"/complete",{"revision":first["revision"],"confirmed":True,"evidence":"Synthetic signed delivery"},409)
        second=self.post(order_path+"/dispatch",{"revision":first["revision"],"quantity":2,"dispatchedOn":self.today,"reference":"SYN-TWO"},201)
        self.post(stage,{"batch":"RELEASE-B1","stage":"reverse","reason":"Synthetic mistake"},409)
        self.post(order_path+"/complete",{"revision":second["revision"],"confirmed":True,"evidence":"Synthetic signed delivery"})
        self.assertEqual(self.get(order_path)["status"],"closed")
        settlement=self.post(order_path+"/settlements",{},201)["id"]
        self.post(f"/settlements/{settlement}/reviews",{"memberId":mid,"status":"agreed","source":"verbal","note":"Synthetic agreement"},201)
        self.post(f"/settlements/{settlement}/approve",{"meetingDate":self.today,"attendance":2,
            "resolution":"SYN-RES","evidence":"Synthetic minutes","confirmed":True})
        ledger=self.post(f"/settlements/{settlement}/payments",{"memberId":mid,"kind":"payment","amountCents":4800,
            "reference":"SYN-RELEASE-PAY","method":"cash"},201)
        earnings=self.get(order_path+"/earnings")
        self.assertEqual(earnings["statements"][0]["pendingCents"],0)
        self.assertEqual(earnings["payments"][0]["id"],ledger["id"])
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_concurrent_partial_receipt_and_idempotency(self):
        lot = self.get("/materials/expected")[0]
        path = f'/api/v1/inventory/expected/{lot["id"]}/receive'
        amount = str(lot["quantity"] / 2 + 1)
        def record(index):
            return self.client.post(path,json={"quantity":amount},headers={**self.auth,"Idempotency-Key":f"receipt-race-{index}"})
        with ThreadPoolExecutor(max_workers=2) as worker:
            results=list(worker.map(record,[1,2]))
        self.assertCountEqual([r.status_code for r in results],[201,409])
        winner=1 if results[0].status_code==201 else 2
        self.assertEqual(record(winner).json(),results[winner-1].json())
        self.assertEqual(self.get("/materials/expected")[0]["quantity"],lot["quantity"]-float(amount))

    def test_custody_protects_other_lot_specific_commitments(self):
        lot = self.get("/inventory")["lots"][0]
        reservation = self.db.execute("""
            INSERT INTO material_reservations(shg_id,order_id,material_id,qty_reserved,needed_from)
            VALUES(1,1,?,10,'2026-12-03T00:00:00Z')
        """, (lot["materialId"],)).lastrowid
        self.db.execute("""
            INSERT INTO material_reservations(shg_id,order_id,material_id,lot_id,qty_reserved,needed_from)
            VALUES(1,2,?,?,?,'2026-12-03T00:00:00Z')
        """, (lot["materialId"],lot["id"],lot["balance"]-2))
        self.db.commit()
        self.post("/inventory/allocations/1",{"lotId":lot["id"],"reservationId":reservation,"action":"issue","quantity":"3"},409)
        self.post("/inventory/allocations/1",{"lotId":lot["id"],"reservationId":reservation,"action":"issue","quantity":"2"},201)
        updated = next(row for row in self.get("/inventory")["lots"] if row["id"]==lot["id"])
        self.assertEqual((updated["balance"],updated["held"]),(lot["balance"],2))

    def test_health_restore_session_and_resource_scope(self):
        self.assertTrue(self.get("/readiness")["ready"])
        with patch("stage05_api.time", SimpleNamespace(monotonic=lambda: 0)):
            expired=self.login()
        with patch("stage05_api.time", SimpleNamespace(monotonic=lambda: 3601)):
            self.assertEqual(self.client.get("/api/v1/auth/me",headers=expired).status_code,401)
        self.get("/orders/DEMO-1%27%20OR%201%3D1",404)
        backup=self.path.with_name("backup.db")
        restored=self.path.with_name("restored.db")
        copy_database(self.path,backup)
        copy_database(backup,restored)
        with closing(sqlite3.connect(restored)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(),(5,))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(),("ok",))
        self.register()
        self.get("/orders/DEMO-1/fulfilment",404)
        self.post("/inventory/lots/1/correct",{"delta":"1","reason":"Cross tenant"},404)
        self.assertEqual(self.client.get("/api/v1/inventory").status_code,401)


if __name__ == "__main__":
    unittest.main()
