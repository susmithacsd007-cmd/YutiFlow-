import os
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend_pg.main import create_app
from stage07_auth import password_hash


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST") == "1" and os.getenv("YUKTI_RUNTIME_TEST_URL"),
            "Requires a seeded disposable PostgreSQL database")
class ProductionTests(TestCase):
    def test_member_report_collection_inspection_and_rework(self):
        url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        email = f"production-{uuid4().hex}@synthetic.invalid"
        with psycopg.connect(url.render_as_string(hide_password=False)) as db:
            shg, template = db.execute("""SELECT w.shg_id,w.id FROM work_allocations w JOIN orders o
                ON o.id=w.order_id WHERE o.order_no='DEMO-1' ORDER BY w.id LIMIT 1""").fetchone()
            member = db.execute("INSERT INTO members(shg_id,name,work_mode) VALUES(%s,'Synthetic producer','home') RETURNING id",
                                (shg,)).fetchone()[0]
            actor = db.execute("SELECT id FROM users WHERE shg_id=%s AND email='coordinator@synthetic.invalid'",
                               (shg,)).fetchone()[0]
            availability = db.execute("""INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
                SELECT %s,w.starts_at,w.starts_at+interval '15 minutes',0.25,'confirmed',%s,now()
                FROM work_allocations w WHERE w.id=%s RETURNING id""",(member,actor,template)).fetchone()[0]
            allocation, item, version = db.execute("""
                INSERT INTO work_allocations(shg_id,order_id,order_item_id,member_id,task_id,availability_id,
                    starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate,fixed_amount)
                SELECT w.shg_id,w.order_id,w.order_item_id,%s,w.task_id,av.id,av.start_at,av.end_at,
                    5,0.25,w.pay_method,w.pay_rate,w.fixed_amount
                FROM work_allocations w CROSS JOIN member_availability av WHERE w.id=%s AND av.id=%s
                RETURNING id,order_item_id,product_version_id
            """,(member,template,availability)).fetchone()
            user = db.execute("""INSERT INTO users(shg_id,email,full_name,password_hash,role)
                VALUES(%s,%s,'Synthetic producer',%s,'viewer') RETURNING id""",
                              (shg,email,password_hash("synthetic-production-pass"))).fetchone()[0]
            db.execute("UPDATE members SET user_id=%s WHERE id=%s",(user,member))
            worker = db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
            db.execute("""INSERT INTO worker_memberships(worker_id,shg_id,member_id,verified_by)
                VALUES(%s,%s,%s,%s) ON CONFLICT(member_id) DO NOTHING""",(worker,shg,member,actor))
            batch = db.execute("""INSERT INTO production_batches(shg_id,order_item_id,product_version_id,reference)
                VALUES(%s,%s,%s,%s) RETURNING id""",(shg,item,version,email)).fetchone()[0]
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            app = create_app()
        with TestClient(app) as client:
            def login(address, password):
                response = client.post("/api/v1/auth/login",json={"email":address,"password":password})
                self.assertEqual(response.status_code,200,response.text)
                return {"Authorization":"Bearer "+response.json()["token"]}

            def post(path, headers, key, body, status=201):
                response = client.post("/api/v1"+path,headers={**headers,"Idempotency-Key":f"b6-{allocation}-{key}"},json=body)
                self.assertEqual(response.status_code,status,response.text)
                return response.json()

            viewer = login(email, "synthetic-production-pass")
            leader = login("coordinator@synthetic.invalid", "yukti-demo")
            work = f"/me/work/{allocation}"
            entry = {"batch_id":batch,"mode":"incremental","quantity":"4"}
            post(work+"/production",viewer,"partial",entry,409)
            post(work+"/response",viewer,"accept",{"decision":"accept"},200)
            keys = ["partial-a","partial-b"]
            def submit(key):
                return client.post("/api/v1"+work+"/production",
                    headers={**viewer,"Idempotency-Key":f"b6-{allocation}-{key}"},json=entry)
            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(submit,keys))
            self.assertCountEqual([response.status_code for response in responses],[201,409])
            winner = next(index for index,response in enumerate(responses) if response.status_code==201)
            report = responses[winner].json()
            self.assertEqual(submit(keys[winner]).json()["id"],report["id"])
            post(work+"/production",viewer,keys[winner],{**entry,"quantity":"3"},409)
            collect = f"/production/reports/{report['id']}/collections"
            post(collect,viewer,"member-collection",{"quantity":"4"},403)
            post(collect,leader,"overshoot",{"quantity":"5"},409)
            collection = post(collect,leader,"physical",{"quantity":"4"})
            inspect = f"/production/collections/{collection['id']}/inspections"
            first = post(inspect,leader,"first",{"accepted":2,"rejected":0,"rework":2,"reason":"Synthetic seam issue"})
            self.assertEqual(first["risk"]["severity"],"warning")
            corrected = {"accepted":2,"rejected":0,"rework":0,"reinspection_of_id":first["id"],
                         "reason":"Synthetic repaired seam inspected"}
            post(inspect,leader,"reinspect",corrected)
            post(inspect,leader,"reuse",corrected,409)
            remaining = post(f"/members/{member}/work/{allocation}/production",leader,"remaining",
                             {"batch_id":batch,"mode":"complete","evidence":"Synthetic verbal production report"})
            self.assertEqual(remaining["quantity"],1)
            history = client.get("/api/v1/me/production",headers=viewer,params={"allocation":allocation})
            self.assertEqual(history.status_code,200,history.text)
            self.assertEqual(sum(row["accepted"] for row in history.json()),4)
            order_path=f"/api/v1/production/orders/{first['risk']['order_id']}"
            progress = client.get(order_path+"/progress",headers=leader)
            self.assertEqual(progress.status_code,200,progress.text)
            self.assertIn(item,[row["order_item_id"] for row in progress.json()["items"]])
            verified = client.get(order_path+"/verified-work",headers=leader)
            self.assertEqual(verified.status_code,200,verified.text)
            self.assertEqual(sum(row["accepted"] for row in verified.json() if row["allocation_id"]==allocation),4)
            self.assertEqual(client.get(order_path+"/verified-work",headers=viewer).status_code,403)
