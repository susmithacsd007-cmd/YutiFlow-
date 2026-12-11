"""Isolated Stage 1 closure tests; never use a shared database."""

from datetime import date, timedelta
import os
from unittest import TestCase, skipUnless
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend_pg.main import create_app


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST") == "1", "Requires a disposable seeded database")
class StageOneClosure(TestCase):
    def connect(self):
        url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def test_lot_consumption_damage_and_release_reconcile_both_balances(self):
        with self.connect() as db:
            try:
                r, shg, material, actor = db.execute("""
                    SELECT id,shg_id,material_id,created_by FROM material_reservations
                    WHERE status='active' AND created_by IS NOT NULL ORDER BY id LIMIT 1
                """).fetchone()
                lot = db.execute("""
                    SELECT id FROM material_lots WHERE material_id=%s AND status='verified' ORDER BY id LIMIT 1
                """, (material,)).fetchone()[0]
                lot_before = db.execute("SELECT balance FROM v_lot_balance WHERE id=%s", (lot,)).fetchone()[0]
                reserved_before = db.execute("SELECT remaining FROM v_reservation_balance WHERE id=%s", (r,)).fetchone()[0]
                db.execute("""INSERT INTO material_lot_commitments(shg_id,reservation_id,material_id,lot_id,quantity)
                    VALUES(%s,%s,%s,%s,4)""", (shg,r,material,lot))
                with self.assertRaises(psycopg.errors.CheckViolation):
                    with db.transaction():
                        db.execute("UPDATE material_reservations SET status='cancelled' WHERE id=%s",(r,))
                insert = """INSERT INTO material_lot_activity(shg_id,reservation_id,lot_id,kind,quantity,actor_id,event_key,reason)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,'Synthetic regression fixture')"""
                for kind, quantity in (("consume",2),("damage",1),("release",1)):
                    db.execute(insert,(shg,r,lot,kind,quantity,actor,f"synthetic-claim-{kind}"))
                balance = db.execute("SELECT balance FROM v_lot_balance WHERE id=%s",(lot,)).fetchone()[0]
                reserved = db.execute("SELECT remaining FROM v_reservation_balance WHERE id=%s",(r,)).fetchone()[0]
                claim = db.execute("SELECT remaining FROM v_lot_claim_balance WHERE reservation_id=%s AND lot_id=%s",(r,lot)).fetchone()[0]
                self.assertEqual((balance,reserved,claim),(lot_before-3,reserved_before-4,0))
                with self.assertRaises(psycopg.errors.CheckViolation):
                    with db.transaction():
                        db.execute(insert,(shg,r,lot,"release",1,actor,"synthetic-excess"))
                with self.assertRaises(psycopg.errors.CheckViolation):
                    with db.transaction():
                        db.execute("""INSERT INTO inventory_movements(lot_id,reservation_id,type,qty_delta)
                            VALUES(%s,%s,'consume',-1)""", (lot,r))
            finally:
                db.rollback()

    @skipUnless(os.getenv("YUKTI_RUNTIME_TEST_URL"), "Requires a separate restricted runtime login")
    def test_multi_item_draft_quotes_shared_stock_and_stays_uncommitted(self):
        with patch.dict(os.environ, {"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            with TestClient(create_app()) as client:
                root="/api/v1"
                login=client.post(root+"/auth/login",json={"email":"coordinator@synthetic.invalid","password":"yukti-demo"})
                self.assertEqual(login.status_code,200,login.text)
                client.headers["Authorization"]="Bearer "+login.json()["token"]
                profile=client.get(root+"/product-profiles").json()[0]
                version=profile["versions"][0]
                item={"variantId":profile["id"],"versionId":version["id"],"unit":version["unit"],
                      "quantity":10,"offeredPrice":"100.00"}
                body={"customer":"Synthetic combined draft","deadline":str(date.today()+timedelta(days=10)),"items":[item,item]}
                created=client.post(root+"/orders",json=body,headers={"Idempotency-Key":"closure-multi-create"})
                self.assertEqual(created.status_code,201,created.text)
                draft=created.json()
                self.assertEqual(len(draft["items"]),2)
                path=f"{root}/orders/{draft['id']}"
                quote=client.post(path+"/evaluate",json={})
                self.assertEqual(quote.status_code,200,quote.text)
                self.assertFalse(quote.json()["feasible"])
                self.assertEqual(quote.json()["assessment"],"no_schedule_found")
                self.assertEqual(len(quote.json()["items"]),2)
                confirmation=client.post(path+"/confirm",headers={"Idempotency-Key":"closure-multi-confirm"},json={
                    "revision":draft["revision"],"acknowledged":False,"reason":""})
                self.assertEqual(confirmation.status_code,422,confirmation.text)
                self.assertEqual(client.get(path).json()["status"],"draft")
                edited=client.post(path+"/edit",headers={"Idempotency-Key":"closure-multi-edit"},json={
                    **body,"revision":draft["revision"],"items":[item]})
                self.assertEqual(edited.status_code,200,edited.text)
                self.assertEqual(len(edited.json()["items"]),1)

    def test_recovery_fingerprint_reflects_resource_additions_removals_and_changes(self):
        with self.connect() as db:
            try:
                order, shg = db.execute("SELECT id,shg_id FROM orders ORDER BY id LIMIT 1").fetchone()
                def fingerprint():
                    return db.execute("SELECT yf20_recovery_fingerprint(%s,%s)",(shg,order)).fetchone()[0]
                base = fingerprint()
                self.assertEqual(len(base),64)
                self.assertEqual(base,fingerprint())
                lot = db.execute("""INSERT INTO material_lots(material_id,qty_expected,unit_cost,available_at)
                    SELECT id,1,1,now()+interval '1 day' FROM materials WHERE shg_id=%s ORDER BY id LIMIT 1 RETURNING id""",(shg,)).fetchone()[0]
                inserted = fingerprint()
                self.assertNotEqual(base,inserted)
                db.execute("UPDATE material_lots SET qty_expected=2 WHERE id=%s",(lot,))
                self.assertNotEqual(inserted,fingerprint())
                db.execute("DELETE FROM material_lots WHERE id=%s",(lot,))
                self.assertEqual(base,fingerprint())
                db.execute("SET TIME ZONE 'UTC'")
                self.assertEqual(base,fingerprint())
            finally:
                db.rollback()

    @skipUnless(os.getenv("YUKTI_RUNTIME_TEST_URL"), "Requires a separate restricted runtime login")
    def test_compensation_proposal_is_audited_and_keeps_rate_unchanged(self):
        with self.connect() as db:
            allocation, old_rate = db.execute("SELECT id,pay_rate FROM work_allocations ORDER BY id LIMIT 1").fetchone()
        with patch.dict(os.environ, {"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            with TestClient(create_app()) as client:
                root="/api/v1"
                login=client.post(root+"/auth/login",json={"email":"coordinator@synthetic.invalid","password":"yukti-demo"})
                self.assertEqual(login.status_code,200,login.text)
                client.headers["Authorization"]="Bearer "+login.json()["token"]
                headers={"Idempotency-Key":"closure-pay-proposal"}
                body={"reason":"Synthetic proposal","payMethod":"unit","rate":"19.25"}
                path=f"{root}/work/allocations/{allocation}/compensation-proposals"
                response=client.post(path,json=body,headers=headers)
                self.assertEqual(response.status_code,201,response.text)
                proposal=response.json()
                self.assertEqual(proposal["status"],"pending_member_consent")
                self.assertEqual(client.post(path,json=body,headers=headers).json(),proposal)
                self.assertEqual(client.post(path,json={**body,"rate":"21"},headers=headers).status_code,409)
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT pay_rate FROM work_allocations WHERE id=%s",(allocation,)).fetchone()[0],old_rate)
            audit = db.execute("""SELECT count(*) FROM audit_events WHERE action='api_compensation_proposal'
                AND new_values->>'key'='closure-pay-proposal'""").fetchone()[0]
            self.assertEqual(audit,1)

    def test_entitlement_view_reconciles_partial_payment_and_reversal(self):
        with self.connect() as db:
            try:
                shg,order,item,task,version,actor=db.execute("""
                    SELECT a.shg_id,a.order_id,a.order_item_id,a.task_id,a.product_version_id,u.id
                    FROM work_allocations a JOIN orders o ON o.id=a.order_id
                    JOIN users u ON u.shg_id=a.shg_id AND u.email='coordinator@synthetic.invalid'
                    WHERE o.order_no='DEMO-1' ORDER BY a.id LIMIT 1
                """).fetchone()
                member=db.execute("""INSERT INTO members(shg_id,name,work_mode)
                    VALUES(%s,'Synthetic reconciliation worker','home') RETURNING id""",(shg,)).fetchone()[0]
                window,start,end=db.execute("""INSERT INTO member_availability(member_id,start_at,end_at,hours,
                    status,confirmed_by,confirmed_at)
                    VALUES(%s,now()+interval '1 day',now()+interval '25 hours',1,'confirmed',%s,now())
                    RETURNING id,start_at,end_at""",(member,actor)).fetchone()
                allocation=db.execute("""INSERT INTO work_allocations(shg_id,order_id,order_item_id,member_id,task_id,
                    availability_id,starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,1,1,'unit',100) RETURNING id
                    """,(shg,order,item,member,task,window,start,end)).fetchone()[0]
                db.execute("""INSERT INTO cash_entries(shg_id,kind,amount,verified_by,evidence_ref)
                    VALUES(%s,'opening',0,%s,'Synthetic reconciliation opening') ON CONFLICT DO NOTHING""",(shg,actor))
                db.execute("""INSERT INTO cash_entries(shg_id,kind,amount,order_id,verified_by,evidence_ref)
                    VALUES(%s,'customer_receipt',100,%s,%s,'Synthetic reconciliation receipt')""",(shg,order,actor))
                batch=db.execute("""INSERT INTO production_batches(shg_id,order_item_id,product_version_id,reference)
                    VALUES(%s,%s,%s,'Synthetic reconciliation batch') RETURNING id""",(shg,item,version)).fetchone()[0]
                report=db.execute("""INSERT INTO production_reports(shg_id,batch_id,order_item_id,product_version_id,
                    allocation_id,reported_by,quantity,idempotency_key,payload_hash,business_event_key)
                    VALUES(%s,%s,%s,%s,%s,%s,1,'closure-reconcile-report',%s,'closure-reconcile-event') RETURNING id
                    """,(shg,batch,item,version,allocation,actor,bytes(32))).fetchone()[0]
                handover=db.execute("""INSERT INTO production_collections(shg_id,report_id,batch_id,quantity,collected_by)
                    VALUES(%s,%s,%s,1,%s) RETURNING id""",(shg,report,batch,actor)).fetchone()[0]
                inspection=db.execute("""INSERT INTO production_inspections(shg_id,collection_id,batch_id,accepted,rejected,rework,inspected_by)
                    VALUES(%s,%s,%s,1,0,0,%s) RETURNING id""",(shg,handover,batch,actor)).fetchone()[0]
                earning=db.execute("""INSERT INTO verified_member_earnings(shg_id,member_id,allocation_id,evidence_inspection_id,
                    compensation_snapshot,amount,verified_by,idempotency_key) VALUES(%s,%s,%s,%s,'{}',100,%s,'closure-earning') RETURNING id
                    """,(shg,member,allocation,inspection,actor)).fetchone()[0]
                db.execute("""INSERT INTO financial_policies(shg_id,version,minimum_voters,minimum_yes_fraction,created_by)
                    VALUES(%s,701,1,1,%s)""",(shg,actor))
                proposal=db.execute("""INSERT INTO payout_proposals(shg_id,policy_version,proposed_by)
                    VALUES(%s,701,%s) RETURNING id""",(shg,actor)).fetchone()[0]
                payout=db.execute("""INSERT INTO payout_items(shg_id,proposal_id,member_id,earning_id,kind,amount)
                    VALUES(%s,%s,%s,%s,'earning',100) RETURNING id""",(shg,proposal,member,earning)).fetchone()[0]
                db.execute("INSERT INTO payout_eligible_members VALUES(%s,%s,%s)",(proposal,shg,member))
                db.execute("""INSERT INTO payout_votes(proposal_id,shg_id,member_id,approves,recorded_by,source)
                    VALUES(%s,%s,%s,true,%s,'synthetic test')""",(proposal,shg,member,actor))
                db.execute("UPDATE payout_proposals SET approved_at=now(),resolution_reference='Synthetic vote' WHERE id=%s",(proposal,))
                event="""INSERT INTO payout_transactions(shg_id,payout_item_id,amount,method,recorded_by,occurred_at,
                    idempotency_key,payload_hash,reverses_id) VALUES(%s,%s,%s,'cash',%s,now(),%s,%s,%s) RETURNING id"""
                first=db.execute(event,(shg,payout,30,actor,"closure-reconcile-cash",bytes(32),None)).fetchone()[0]
                db.execute(event,(shg,payout,10,actor,"closure-reconcile-cash-two",bytes(32),None))
                def balance():
                    return db.execute("""SELECT verified_earnings,net_paid,outstanding FROM v_verified_entitlement_balance
                        WHERE earning_id=%s""",(earning,)).fetchone()
                self.assertEqual(balance(),(100,40,60))
                db.execute(event,(shg,payout,30,actor,"closure-reconcile-reversal",bytes(32),first))
                self.assertEqual(balance(),(100,10,90))
            finally:
                db.rollback()
