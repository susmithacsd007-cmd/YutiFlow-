"""Stage 1 remediation tests for disposable PostgreSQL databases only."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import os
from unittest import TestCase, skipUnless
from unittest.mock import patch

import psycopg
from psycopg import sql
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend_pg.main import create_app
from stage07_auth import password_hash


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST") == "1", "Requires a disposable synthetic PostgreSQL database")
class Remediation(TestCase):
    def connect(self):
        url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def test_scope_clears_when_connection_is_reused(self):
        with self.connect() as db:
            groups = [row[0] for row in db.execute("""SELECT id FROM shgs
                WHERE registration_no IN ('SYNTHETIC-DEMO-V1','SYNTHETIC-ISOLATION-V1') ORDER BY id""")]
            self.assertEqual(len(groups), 2)
            db.execute("SET ROLE yukti_runtime")
            try:
                for group in groups:
                    db.execute("SELECT set_config('yuktiflow.shg_id',%s,true)", (str(group),))
                    self.assertEqual(db.execute("SELECT id FROM shgs").fetchall(), [(group,)])
                    self.assertFalse(db.execute("SELECT 1 FROM order_items WHERE shg_id<>%s", (group,)).fetchall())
                    self.assertEqual(db.execute(
                        "UPDATE orders SET customer_name=customer_name WHERE shg_id<>%s", (group,)
                    ).rowcount, 0)
                    db.commit()
                    self.assertEqual(db.execute("SELECT count(*) FROM shgs").fetchone()[0], 0)
                    self.assertEqual(db.execute("SELECT count(*) FROM product_tasks").fetchone()[0], 0)
                    self.assertEqual(db.execute("SELECT count(*) FROM v_lot_balance").fetchone()[0], 0)
                    db.commit()
                for table in ("workers", "verified_member_earnings", "payout_transactions", "payments"):
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        with db.transaction():
                            db.execute(sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table)))
            finally:
                db.rollback()
                db.execute("RESET ROLE")

    def test_legacy_member_payments_and_rate_edits_are_rejected(self):
        with self.connect() as db:
            tenant, order, member, alloc = db.execute("""
                SELECT shg_id,order_id,member_id,id FROM work_allocations ORDER BY id LIMIT 1
            """).fetchone()
            actor = db.execute("SELECT id FROM users WHERE shg_id=%s LIMIT 1", (tenant,)).fetchone()[0]
            for kind in ("advance", "payment"):
                with self.assertRaises(psycopg.errors.CheckViolation):
                    with db.transaction():
                        db.execute("""INSERT INTO payments(shg_id,order_id,party,member_id,kind,amount,paid_at,recorded_by)
                            VALUES(%s,%s,'member',%s,%s,10,now(),%s)""", (tenant,order,member,kind,actor))
            with self.assertRaises(psycopg.errors.CheckViolation):
                with db.transaction():
                    db.execute("UPDATE work_allocations SET pay_rate=pay_rate+1 WHERE id=%s",(alloc,))
            with self.assertRaises(psycopg.errors.CheckViolation):
                with db.transaction():
                    db.execute("DELETE FROM work_allocations WHERE id=%s",(alloc,))
            unchanged = db.execute("UPDATE work_allocations SET pay_rate=pay_rate WHERE id=%s",(alloc,))
            self.assertEqual(unchanged.rowcount,1)
            db.rollback()

    def test_legacy_recovery_cannot_apply_caller_fingerprint(self):
        with self.connect() as db:
            order, current_version, shg = db.execute("""SELECT id,current_version,shg_id FROM orders ORDER BY id LIMIT 1""").fetchone()
            actor = db.execute("SELECT id FROM users WHERE shg_id=%s LIMIT 1", (shg,)).fetchone()[0]
            plan = db.execute("""INSERT INTO recovery_plans(order_id,source_order_version,input_fingerprint,created_by)
                VALUES(%s,%s,'prior-resource-fingerprint',%s) RETURNING id""",(order,current_version,actor)).fetchone()[0]
            candidate = db.execute("""INSERT INTO recovery_candidates(plan_id,label,scenario_inputs,feasibility)
                VALUES(%s,'Synthetic proposal','{"schema_version":1}','feasible') RETURNING id""",(plan,)).fetchone()[0]
            db.execute("INSERT INTO workers DEFAULT VALUES")
            with self.assertRaises(psycopg.errors.CheckViolation):
                with db.transaction():
                    db.execute("SELECT public.approve_recovery_plan(%s,%s,%s,'audit-recovery','prior-resource-fingerprint',true)",(plan,candidate,actor))
            self.assertEqual(db.execute("SELECT status FROM recovery_plans WHERE id=%s",(plan,)).fetchone()[0],"open")
            self.assertFalse(db.execute("SELECT is_approved FROM recovery_candidates WHERE id=%s",(candidate,)).fetchone()[0])
            db.rollback()

    def test_report_replays_partial_and_concurrent_completion(self):
        with self.connect() as db:
            tenant, item, alloc = db.execute("""INSERT INTO work_allocations
                (shg_id,order_id,order_item_id,member_id,task_id,availability_id,starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate)
                SELECT shg_id,order_id,order_item_id,member_id,task_id,availability_id,
                    ends_at+interval '1 hour',ends_at+interval '2 hours',5,1,pay_method,pay_rate
                FROM work_allocations ORDER BY id LIMIT 1 RETURNING shg_id,order_item_id,id""").fetchone()
            version = db.execute("SELECT product_version_id FROM order_items WHERE id=%s",(item,)).fetchone()[0]
            batch = db.execute("""INSERT INTO production_batches(shg_id,order_item_id,product_version_id,reference)
                VALUES(%s,%s,%s,'Synthetic remediation ' || %s::text) RETURNING id""",(tenant,item,version,alloc)).fetchone()[0]
            actor = db.execute("SELECT id FROM users WHERE shg_id=%s LIMIT 1",(tenant,)).fetchone()[0]
            insert = """INSERT INTO production_reports(shg_id,batch_id,order_item_id,product_version_id,
                allocation_id,reported_by,idempotency_key,payload_hash,business_event_key,quantity,report_mode)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING quantity"""
            scope = (tenant,batch,item,version,alloc,actor)
            def args(req,event,quantity,mode):
                return (*scope,f"{alloc}-{req}",bytes(32),f"{alloc}-{event}",quantity,mode)
            for key in ("first", "second"):
                self.assertEqual(db.execute(insert,args(key,key,1,"incremental")).fetchone()[0],1)
            with self.assertRaises(psycopg.errors.UniqueViolation):
                with db.transaction():
                    db.execute(insert,args("fresh-request","first",1,"incremental"))
            with self.assertRaises(psycopg.errors.CheckViolation):
                with db.transaction():
                    db.execute(insert,args("excess","excess",4,"incremental"))
        barrier = Barrier(2)
        def complete(key):
            try:
                with self.connect() as db:
                    db.execute("SET LOCAL statement_timeout='5s'")
                    barrier.wait(timeout=5)
                    return db.execute(insert,args(key,key,100,"complete")).fetchone()[0]
            except psycopg.errors.CheckViolation:
                return "blocked"
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(complete,("complete-1","complete-2"))),[3,"blocked"])

    @skipUnless(os.getenv("YUKTI_RUNTIME_TEST_URL"), "Requires a separate restricted runtime login")
    def test_api_isolates_two_authenticated_synthetic_shgs(self):
        with self.connect() as db:
            db.execute("""UPDATE users SET archived_at=NULL,password_hash=%s
                WHERE email='isolation@synthetic.invalid'""",(password_hash("synthetic-remediation-only"),))
        with patch.dict(os.environ, {"DATABASE_URL": os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            with TestClient(create_app()) as client:
                root="/api/v1"
                def sign_in(email, password):
                    response=client.post(root+"/auth/login",json={"email":email,"password":password})
                    self.assertEqual(response.status_code,200,response.text)
                    return {"Authorization":"Bearer "+response.json()["token"]}
                a=sign_in("coordinator@synthetic.invalid","yukti-demo")
                b=sign_in("isolation@synthetic.invalid","synthetic-remediation-only")
                self.assertEqual(client.get(root+"/orders/DEMO-1",headers=a).status_code,200)
                self.assertEqual(client.get(root+"/orders/DEMO-1",headers=b).status_code,404)
                self.assertEqual(client.get(root+"/orders").status_code,401)
                self.assertEqual(client.get(root+"/orders/DEMO-1",headers=a).status_code,200)
