"""Restricted-login transaction tests against an isolated PostgreSQL fixture."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend_pg.main import create_app


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST")=="1" and os.getenv("YUKTI_RUNTIME_TEST_URL"),
            "Requires isolated seeded PostgreSQL and a restricted runtime login")
class InventoryTransactions(TestCase):
    def setUp(self):
        self.admin_url=make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")

    def db(self):
        url=self.admin_url
        return psycopg.connect(url.render_as_string(hide_password=False))

    def fixture(self, allocate):
        nonce=uuid4().hex[:12]
        with self.db() as db:
            shg,actor=db.execute("SELECT shg_id,id FROM users WHERE email='coordinator@synthetic.invalid'").fetchone()
            task,version=db.execute("""SELECT t.id,v.id FROM product_tasks t JOIN product_versions v
                ON v.id=t.product_version_id WHERE v.shg_id=%s AND v.status='published' ORDER BY t.id LIMIT 1""",(shg,)).fetchone()
            source,target=[db.execute("""INSERT INTO stock_locations(shg_id,kind,name)
                VALUES(%s,'facility',%s) RETURNING id""",(shg,f"{nonce}-{kind}")).fetchone()[0] for kind in ("a","b")]
            material=db.execute("INSERT INTO materials(shg_id,name,stock_unit) VALUES(%s,%s,'m') RETURNING id",
                                 (shg,f"Synthetic {nonce}")).fetchone()[0]
            lot=db.execute("""INSERT INTO material_lots(material_id,location_id,qty_expected,qty_received,unit_cost,
                 available_at,received_at,verified_at,verified_by,status)
                 VALUES(%s,%s,20,20,5,now(),now(),now(),%s,'verified') RETURNING id""",(material,source,actor)).fetchone()[0]
            ref=f"TEST-{nonce}"
            order=db.execute("""INSERT INTO orders(shg_id,product_version_id,order_no,customer_name,
                   quantity,offered_unit_price,due_at,status,confirmed_at,confirmed_by)
                   VALUES(%s,%s,%s,'Synthetic transaction',4,100,now()+interval '5 days','confirmed',now(),%s)
                   RETURNING id""",(shg,version,ref,actor)).fetchone()[0]
            reserve=db.execute("SELECT reserve_material(%s,%s,6,now(),NULL,false,%s)",(order,material,actor)).fetchone()[0]
            home=None
            if allocate:
                member=db.execute("INSERT INTO members(shg_id,name,work_mode) VALUES(%s,%s,'home') RETURNING id",
                                  (shg,f"Synthetic assignee {nonce}")).fetchone()[0]
                home=db.execute("""INSERT INTO stock_locations(shg_id,name,kind,member_id)
                    VALUES(%s,%s,'member_home',%s) RETURNING id""",(shg,f"{nonce}-home",member)).fetchone()[0]
                window=db.execute("""INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
                    VALUES(%s,now()+interval '1 day',now()+interval '1 day 3 hours',3,'confirmed',%s,now())
                    RETURNING id,start_at""",(member,actor)).fetchone()
                db.execute("""INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,availability_id,starts_at,ends_at,
                     assigned_qty,assigned_hours,pay_method,pay_rate)
                     VALUES(%s,%s,%s,%s,%s,%s,%s+interval '1 hour',4,1,'unit',10)""",
                     (shg,order,member,task,window[0],window[1],window[1]))
        return ref,order,reserve,lot,source,target,home

    def sign_in(self,client):
        response=client.post("/api/v1/auth/login",json={"email":"coordinator@synthetic.invalid","password":"yukti-demo"})
        self.assertEqual(response.status_code,200,response.text)
        client.headers["Authorization"]="Bearer "+response.json()["token"]

    def post(self,client,path,key,body):
        return client.post("/api/v1"+path,headers={"Idempotency-Key":"synthetic-"+key},json=body)

    def test_transfer_handover_consumption_and_return_conserve_quantity(self):
        ref,_,reserve,lot,source,target,home=self.fixture(True)
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            with TestClient(create_app()) as client:
                self.sign_in(client)
                custody=f"/inventory/lots/{lot}/custody"
                transfer={"sourceLocationId":source,"destinationLocationId":target,"action":"transfer","reason":"Synthetic transfer"}
                response=self.post(client,custody,f"{lot}-transfer",transfer)
                self.assertEqual(response.status_code,200,response.text)
                claim=self.post(client,f"/orders/{ref}/lot-claims",f"{lot}-claim",
                                {"reservationId":reserve,"lotId":lot,"quantity":"4"})
                self.assertEqual(claim.status_code,201,claim.text)
                handover={"sourceLocationId":target,"destinationLocationId":home,"action":"handover","orderNo":ref,
                          "reason":"Synthetic handover"}
                response=self.post(client,custody,f"{lot}-handover",handover)
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual(self.post(client,custody,f"{lot}-handover",handover).json(),response.json())
                self.assertEqual(self.post(client,custody,f"{lot}-invalid",transfer).status_code,409)
                movement={"reservationId":reserve,"lotId":lot,"kind":"consume","quantity":"2",
                          "eventKey":f"synthetic-{lot}-consume","reason":"Synthetic consumption"}
                p=f"/orders/{ref}/lot-activity"
                consumed=self.post(client,p,f"{lot}-consume",movement)
                self.assertEqual(consumed.status_code,201,consumed.text)
                self.assertEqual(self.post(client,p,f"{lot}-replay",movement).json(),consumed.json())
                returned={"sourceLocationId":home,"destinationLocationId":target,"action":"return","orderNo":ref,
                          "reason":"Synthetic return"}
                response=self.post(client,custody,f"{lot}-return",returned)
                self.assertEqual(response.status_code,200,response.text)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT location_id FROM material_lots WHERE id=%s",(lot,)).fetchone()[0],target)
            self.assertEqual(db.execute("SELECT balance FROM v_lot_balance WHERE id=%s",(lot,)).fetchone()[0],18)
            self.assertEqual(db.execute("SELECT remaining FROM v_reservation_balance WHERE id=%s",(reserve,)).fetchone()[0],4)
            self.assertEqual(db.execute("SELECT count(*) FROM inventory_movements WHERE lot_id=%s",(lot,)).fetchone()[0],1)

    def test_cancellation_rolls_back_then_releases_once_under_concurrency(self):
        ref,order,reserve,lot,*_=self.fixture(False)
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            with TestClient(create_app()) as client:
                self.sign_in(client)
                path=f"/orders/{ref}"
                claim=self.post(client,path+"/lot-claims",f"{lot}-cancel-claim",
                                {"reservationId":reserve,"lotId":lot,"quantity":"4"})
                self.assertEqual(claim.status_code,201,claim.text)
                current=client.get("/api/v1"+path).json()["revision"]
                stale={"revision":current+1,"reason":"Synthetic cancellation"}
                self.assertEqual(self.post(client,path+"/cancel",f"{lot}-stale",stale).status_code,409)
                with self.db() as db:
                    self.assertEqual(db.execute("SELECT remaining FROM v_reservation_balance WHERE id=%s",(reserve,)).fetchone()[0],6)
                with self.db() as db:
                    db.execute(f"""CREATE FUNCTION public.yf20_test_fail_cancel() RETURNS trigger LANGUAGE plpgsql AS $$
                      BEGIN
                        IF NEW.id={order} AND NEW.status='cancelled' THEN
                          RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Synthetic final-transition failure';
                        END IF;
                        RETURN NEW;
                      END $$""")
                    db.execute("""CREATE TRIGGER yf20_test_fail_cancel BEFORE UPDATE OF status ON public.orders
                      FOR EACH ROW EXECUTE FUNCTION public.yf20_test_fail_cancel()""")
                try:
                    failed = self.post(client,path+"/cancel",f"{lot}-forced-rollback",
                                       {"revision":current,"reason":"Synthetic rollback"})
                    self.assertEqual(failed.status_code,409,failed.text)
                    with self.db() as db:
                        self.assertEqual(db.execute("SELECT remaining FROM v_reservation_balance WHERE id=%s",(reserve,)).fetchone()[0],6)
                        self.assertEqual(db.execute("SELECT count(*) FROM material_lot_activity WHERE reservation_id=%s",(reserve,)).fetchone()[0],0)
                finally:
                    with self.db() as db:
                        db.execute("DROP TRIGGER yf20_test_fail_cancel ON public.orders")
                        db.execute("DROP FUNCTION public.yf20_test_fail_cancel()")
                body={"revision":current,"reason":"Synthetic cancellation"}
                barrier=Barrier(2)
                def cancel(suffix):
                    barrier.wait(timeout=5)
                    return self.post(client,path+"/cancel",f"{lot}-cancel-{suffix}",body)
                with ThreadPoolExecutor(2) as pool:
                    first,second=pool.map(cancel,(1,2))
                self.assertCountEqual([first.status_code,second.status_code],[200,409])
                winner=1 if first.status_code==200 else 2
                self.assertEqual(self.post(client,path+"/cancel",f"{lot}-cancel-{winner}",body).status_code,200)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT status FROM orders WHERE id=%s",(order,)).fetchone()[0],"cancelled")
            self.assertEqual(db.execute("SELECT remaining FROM v_reservation_balance WHERE id=%s",(reserve,)).fetchone()[0],0)
            self.assertEqual(db.execute("SELECT balance FROM v_lot_balance WHERE id=%s",(lot,)).fetchone()[0],20)
            self.assertEqual(db.execute("SELECT count(*) FROM material_lot_activity WHERE reservation_id=%s",(reserve,)).fetchone()[0],1)
