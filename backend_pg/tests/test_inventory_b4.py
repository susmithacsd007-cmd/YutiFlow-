"""Restricted-role B4 acceptance on a disposable PostgreSQL database."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest import skipUnless
from unittest.mock import patch
import os

from fastapi.testclient import TestClient

from backend_pg.main import create_app
from backend_pg.tests.test_inventory_transactions import InventoryTransactions


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST")=="1" and os.getenv("YUKTI_RUNTIME_TEST_URL"),
            "Requires disposable PostgreSQL and an independent runtime login")
class InventoryB4(InventoryTransactions):
    def test_procurement_stock_and_idempotency(self):
        with patch.dict(os.environ, {"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            with TestClient(create_app()) as client:
                self.sign_in(client)
                now=datetime.now(timezone.utc)
                nonce=uuid4().hex[:12]
                def post(path,value,status=201,operation=None):
                    response=client.post("/api/v1/inventory"+path,json=value,
                                         headers={"Idempotency-Key":nonce+(operation or uuid4().hex[:8])})
                    self.assertEqual(response.status_code,status,response.text)
                    return response.json()
                mat=post("/materials",{"name":f"Synthetic B4 {nonce}","stock_unit":"kg"})["id"]
                loc=post("/locations",{"name":f"Synthetic facility {nonce}","kind":"facility","purpose":"storage"})["id"]
                other_loc=post("/locations",{"name":f"Synthetic collection {nonce}","kind":"facility","purpose":"collection"})["id"]
                supplier=post("/suppliers",{"name":f"Synthetic supplier {nonce}"})["id"]
                line=post("/purchases",{"reference":nonce,"supplier_id":supplier,"material_id":mat,"location_id":loc,
                    "quantity":"100","unit":"kg","unit_cost":"35","expected_at":now.isoformat(),
                    "pack_quantity":"25","minimum_quantity":"60","whole_packs":True})["line_id"]
                demand={"material_id":mat,"location_id":loc,"needed_at":(now+timedelta(days=1)).isoformat(),
                        "quantity":"100","unit":"kg"}
                with self.db() as db:
                    foreign=db.execute("""INSERT INTO materials(shg_id,name,stock_unit)
                        SELECT id,%s,'kg' FROM shgs WHERE registration_no='SYNTHETIC-ISOLATION-V1'
                        RETURNING id""",(f"Synthetic foreign material {nonce}",)).fetchone()[0]
                post("/availability",{**demand,"material_id":foreign},404)
                result=post("/availability",demand,200)
                self.assertEqual(float(result["conditional"]),100)
                self.assertEqual(float(result["physical"]),0)
                path=f"/purchases/lines/{line}/receipts"
                receipt={"receipt_reference":"delivery-1","accepted":"60","rejected":"10","unit":"kg","evidence":"Synthetic checked delivery"}
                received=post(path,receipt,operation="receive")
                self.assertEqual(post(path,receipt,operation="receive"),received)
                post(path,{**receipt,"accepted":"61"},409,operation="receive")
                post(path,receipt,409)
                post(path,{**receipt,"receipt_reference":"delivery-2","accepted":"0","rejected":"31"},409)
                post(path,{**receipt,"receipt_reference":"delivery-2","accepted":"1","rejected":"0","unit":"l"},422)
                result=post("/availability",demand,200)
                self.assertEqual(tuple(float(result[k]) for k in ("free","conditional","shortage")),(60,30,40))
                self.assertEqual(float(post("/availability",{**demand,"location_id":other_loc},200)["free"]),0)
                post(path,{**receipt,"receipt_reference":"delivery-2","accepted":"0","rejected":"30"})
                self.assertEqual(float(post("/availability",demand,200)["conditional"]),0)
                lot=received["lot_id"]
                post(f"/lots/{lot}/adjustments",{"quantity":"61","unit":"kg","direction":"decrease","reason":"Synthetic"},409)
                post(f"/lots/{lot}/adjustments",{"quantity":"1","unit":"kg","direction":"damage","reason":"Synthetic dent"})
                result=client.get(f"/api/v1/inventory/lots/{lot}/movements")
                self.assertEqual(result.status_code,200,result.text)
                self.assertEqual(len(result.json()),1)
                self.assertEqual(float(post("/availability",demand,200)["free"]),59)
                roll=post("/lots/opening",{"material_id":mat,"location_id":loc,"quantity":"5","unit":"kg",
                    "unit_cost":"45","evidence":"Synthetic opening count","expires_at":(now+timedelta(hours=1)).isoformat()})
                self.assertGreater(roll["lot_id"],0)
                self.assertEqual(float(post("/availability",demand,200)["free"]),59)
                self.assertEqual(client.get("/api/v1/inventory/finished-goods",
                         params={"location_id":loc,"needed_at":demand["needed_at"]}).json(),[])
                self.assertEqual(client.put(f"/api/v1/inventory/materials/{mat}",json={
                    "name":f"Synthetic retained {nonce}","active":False}).status_code,200)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT unit_cost FROM material_lots WHERE id=%s",(lot,)).fetchone()[0],35)
            self.assertEqual(db.execute("SELECT count(*) FROM procurement_receipts WHERE purchase_line_id=%s",(line,)).fetchone()[0],2)

    def test_release_updates_claim_not_physical_stock(self):
        ref,_,reservation,lot,*_=self.fixture(False)
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            with TestClient(create_app()) as client:
                self.sign_in(client)
                claim=self.post(client,f"/orders/{ref}/lot-claims",f"{lot}-b4-claim",
                                {"reservationId":reservation,"lotId":lot,"quantity":"4"})
                self.assertEqual(claim.status_code,201,claim.text)
                response=self.post(client,f"/inventory/lots/{lot}/release",f"{lot}-b4-release",
                                   {"reservation_id":reservation,"quantity":"2","unit":"m","reason":"Synthetic release"})
                self.assertEqual(response.status_code,201,response.text)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT balance FROM v_lot_balance WHERE id=%s",(lot,)).fetchone()[0],20)
            self.assertEqual(db.execute("SELECT remaining FROM v_lot_claim_balance WHERE reservation_id=%s",
                                        (reservation,)).fetchone()[0],2)
            self.assertEqual(db.execute("SELECT remaining FROM v_reservation_balance WHERE id=%s",
                                        (reservation,)).fetchone()[0],4)

    def test_two_claims_cannot_overbook_one_lot(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        ref,order,first,lot,location,*_=self.fixture(False)
        with self.db() as db:
            material,shg,actor=db.execute("""SELECT l.material_id,l.shg_id,l.verified_by
                FROM material_lots l WHERE l.id=%s""",(lot,)).fetchone()
            db.execute("UPDATE material_lots SET qty_received=100,qty_expected=100 WHERE id=%s",(lot,))
            db.execute("""INSERT INTO material_lots(material_id,location_id,qty_expected,qty_received,unit_cost,
                available_at,received_at,verified_at,verified_by,status)
                VALUES(%s,%s,100,100,5,now(),now(),now(),%s,'verified')""",(material,location,actor))
            db.execute("UPDATE material_reservations SET qty_reserved=60 WHERE id=%s",(first,))
            second=db.execute("SELECT reserve_material(%s,%s,60,now(),NULL,false,%s)",
                              (order,material,actor)).fetchone()[0]
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            with TestClient(create_app()) as client:
                self.sign_in(client)
                barrier=Barrier(2)
                def claim(reservation):
                    barrier.wait(timeout=5)
                    return self.post(client,f"/orders/{ref}/lot-claims",f"b4-race-{reservation}",
                        {"reservationId":reservation,"lotId":lot,"quantity":"60"}).status_code
                with ThreadPoolExecutor(2) as pool:
                    self.assertCountEqual(list(pool.map(claim,(first,second))),[201,409])
        with self.db() as db:
            self.assertEqual(db.execute("SELECT sum(quantity) FROM material_lot_commitments WHERE lot_id=%s",
                                        (lot,)).fetchone()[0],60)
