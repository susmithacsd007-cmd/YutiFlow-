import os
from datetime import date,timedelta
from decimal import Decimal
from unittest import TestCase,skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend_pg.main import create_app
from stage07_auth import password_hash


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST")=="1" and os.getenv("YUKTI_RUNTIME_TEST_URL"),
            "Requires disposable PostgreSQL and a separate restricted login")
class ManufacturingPostgreSQL(TestCase):
    def connect(self,key="DATABASE_URL"):
        url=make_url(os.environ[key]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def fixture(self):
        nonce=uuid4().hex
        accounts=[]
        with self.connect() as db:
            for n in range(2):
                shg=db.execute("INSERT INTO shgs(name) VALUES(%s) RETURNING id",(f"Synthetic B3 {nonce}-{n}",)).fetchone()[0]
                email=f"b3-{nonce}-{n}@synthetic.invalid"
                db.execute("""INSERT INTO users(shg_id,full_name,email,password_hash)
                    VALUES(%s,'Synthetic B3 coordinator',%s,%s)""",(shg,email,password_hash("synthetic-b3-password")))
                material=db.execute("""INSERT INTO materials(shg_id,name,stock_unit)
                    VALUES(%s,'Synthetic fabric','m') RETURNING id""",(shg,)).fetchone()[0]
                accounts.append((shg,email,material))
        return accounts

    def test_scoped_catalogue_draft_publish_quote_and_history(self):
        (shg,email,material),(_,other_email,foreign_material)=self.fixture()
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            app=create_app()

        def check(response,status=200):
            self.assertEqual(response.status_code,status,response.text)
            return response.json()

        base="/api/v1/catalog"
        with TestClient(app) as client:
            def login(address):
                result=check(client.post("/api/v1/auth/login",json={"email":address,"password":"synthetic-b3-password"}))
                return {"Authorization":"Bearer "+result["token"]}

            headers=login(email)
            foreign=login(other_email)
            product=check(client.post(base+"/products",headers=headers,json={"name":"Synthetic bag","category":"Textiles"}),201)
            product_path=base+f"/products/{product['id']}"
            check(client.get(product_path,headers=foreign),404)
            check(client.put(product_path,headers=foreign,json={"name":"Foreign write"}),404)
            self.assertEqual(check(client.put(product_path,headers=headers,json={
                "name":"Synthetic tote","category":"Textiles"}))["name"],"Synthetic tote")
            check(client.put(base+"/categories/Textiles",headers=headers,json={"name":"Cloth goods"}))
            self.assertEqual(check(client.get(base+"/categories",headers=headers)),["Cloth goods"])
            variant=check(client.post(product_path+"/variants",headers=headers,
                json={"name":"Blue","sku":"TOTE-BLUE","attributes":{"colour":"blue","size":2,"lined":True}}),201)
            self.assertEqual(variant["attributes"],{"colour":"blue","size":2,"lined":True})
            other_product=check(client.post(base+"/products",headers=headers,json={"name":"Other synthetic"}),201)
            versions=product_path+f"/variants/{variant['id']}/profiles"
            bad_versions=base+f"/products/{other_product['id']}/variants/{variant['id']}/profiles"
            draft={"finished_unit":"bag","batch_size":"50","packaging":"0","variable_overhead":"0",
                "fixed_overhead":"0","pricing_method":"margin","target":"0.2",
                "planning":{"planning_yield":"0.9","first_pass_yield":"0.9","rework_recovery":"0.5",
                    "rework_cost_per_failure":"0","delivery":"0","fee":"0","work_mode":"hybrid"}}
            check(client.post(bad_versions,headers=headers,json=draft),404)
            created=check(client.post(versions,headers=headers,json=draft),201)
            version=created["id"]
            path=base+f"/profiles/{version}"
            check(client.get(path,headers=foreign),404)
            check(client.post(path+"/publish",headers=headers,json={"revision":1}),422)
            self.assertIn("quality",check(client.get(path+"/validation",headers=headers))["missing"])
            self.assertEqual(check(client.post(path+"/quote",headers=headers,json={"output":100}))["status"],"INSUFFICIENT_DATA")
            bom={"material_id":material,"quantity":"50","unit":"cm","basis":"unit",
                 "waste_basis":"gross","wastage":"0.1","unit_cost":"30"}
            body={**draft,"revision":1,"bom":[bom],"stages":[
                {"name":"Stitch","kind":"active","duration_basis":"per_unit","hours":"0.25",
                 "required_skill":"Stitching","equipment_requirement":"Sewing machine",
                 "pay":{"basis":"piece","rate":"12","piece_basis":"starts"}},
                {"name":"Rest","kind":"passive","duration_basis":"fixed","hours":"1","predecessor":1}],
                "quality":[{"name":"Seam check","rule":"Inspect seams","rework_stage":1}]}
            check(client.put(path,headers=headers,json={**body,"bom":[{**bom,"material_id":foreign_material}]}),422)
            check(client.put(path,headers=headers,json={**body,"bom":[{**bom,"unit":"kg"}]}),422)
            updated=check(client.put(path,headers=headers,json=body))
            self.assertEqual(updated["draft_revision"],2)
            self.assertTrue(check(client.get(path+"/validation",headers=headers))["ready"])
            self.assertEqual(check(client.post(path+"/quote",headers=headers,
                json={"output":100,"offered":"10"}))["planned_starts"],112)
            quote=check(client.post(path+"/quote",headers=headers,json={"output":100,"offered":"10"}))
            self.assertTrue(quote["below_floor"])
            self.assertEqual(quote["expected_starts_information_only"],106)
            self.assertEqual(quote["material_requirements"][0]["unit"],"m")
            published=check(client.post(path+"/publish",headers=headers,json={"revision":2}))
            self.assertEqual(published["status"],"published")
            self.assertIsNotNone(published["published_by"])
            location=check(client.post("/api/v1/inventory/locations",headers=headers,json={
                "name":"Synthetic estimate facility","kind":"facility","purpose":"production"}),201)
            inventory_quote=check(client.post(f"/api/v1/inventory/availability/profile/{version}",
                headers=headers,json={"location_id":location["id"],"output":100,
                    "needed_at":"2099-01-01T00:00:00Z"}))
            self.assertEqual(inventory_quote["planned_starts"],112)
            self.assertEqual(inventory_quote["materials"][0]["shortage"],quote["material_requirements"][0]["quantity"])
            from datetime import datetime, timezone

            planned="/api/v1/planned-orders"
            deadline=(datetime.now(timezone.utc)+timedelta(days=7)).isoformat()
            item={"variant_id":variant["id"],"version_id":version,"quantity":3,"offered_price":"10"}
            order_body={"buyer":"Synthetic buyer","delivery_terms":"Pickup","delivery_location":"Synthetic centre",
                        "deadline":deadline,"stock_location_id":location["id"],"items":[item,{**item,"quantity":5}]}
            def write(method,path,body,key,status):
                return check(client.request(method,path,json=body,headers={**headers,"Idempotency-Key":key}),status)
            order=write("POST",planned,order_body,"b5-create-1",201)
            order_path=f"{planned}/{order['id']}"
            self.assertEqual(len(order["items"]),2)
            check(client.get(order_path,headers=foreign),404)
            write("POST",planned,{**order_body,"items":[{**item,"variant_id":0}]},"b5-invalid-1",422)
            first=write("POST",order_path+"/quotes",{"revision":1},"b5-quote-1",201)
            self.assertEqual(first,write("POST",order_path+"/quotes",{"revision":1},"b5-quote-1",201))
            self.assertEqual(len(first["snapshot"]["lines"]),2)
            self.assertEqual(Decimal(first["snapshot"]["agreed_value"]),Decimal("80.00"))
            self.assertTrue(first["snapshot"]["lines"][0]["production_estimate"]["below_floor"])
            self.assertEqual(write("PUT",order_path,{**order_body,"revision":1},"b5-edit-1",200)["current_version"],2)
            write("POST",order_path+"/quotes",{"revision":1},"b5-stale-1",409)
            second=write("POST",order_path+"/quotes",{"revision":2},"b5-quote-2",201)
            self.assertEqual(second["revision"],2)
            self.assertEqual(check(client.get(order_path+"/quotes",headers=headers))[0],first)
            write("POST",order_path+"/evaluations",{"quote_revision":1},"b5-evaluate-stale",409)
            evidence=write("POST",order_path+"/evaluations",{"quote_revision":2},"b5-evaluate-2",201)
            evaluation=evidence["snapshot"]
            self.assertEqual(evaluation["verdict"],"INSUFFICIENT_DATA")
            self.assertIn("verified_opening_cash",evaluation["missing"])
            self.assertTrue(any(key.endswith("equipment_capacity") for key in evaluation["missing"]))
            self.assertEqual(len(evaluation["material_requirements"]),1)
            self.assertEqual(len(evaluation["fingerprint"]),64)
            request={"evaluation_revision":evidence["revision"],"fingerprint":"0"*64}
            rejected=check(client.post(order_path+"/confirm",headers=headers,json=request),409)
            self.assertEqual(rejected["detail"]["code"],"stale_evaluation")
            request["fingerprint"]=evaluation["fingerprint"]
            rejected=check(client.post(order_path+"/confirm",headers=headers,json=request),409)
            self.assertEqual(rejected["detail"]["code"],"order_not_proven_feasible")
            self.assertEqual(check(client.get(order_path,headers=headers))["status"],"draft")

            legacy=client.post("/api/v1/orders",headers={**headers,"Idempotency-Key":"synthetic-b3-gated"},json={
                "customer":"Synthetic buyer","deadline":(date.today()+timedelta(days=7)).isoformat(),
                "items":[{"variantId":str(variant["id"]),"versionId":str(version),"unit":"bag",
                          "quantity":1,"offeredPrice":"10"}]})
            self.assertEqual(legacy.status_code,422,legacy.text)
            self.assertEqual(legacy.json()["detail"]["code"],"invalid_product_version")
            check(client.put(path,headers=headers,json={**body,"revision":2}),409)
            check(client.post(path+"/publish",headers=headers,json={"revision":1}),409)
            next_draft={key:value for key,value in body.items() if key!="revision"}
            next_version=check(client.post(versions,headers=headers,json=next_draft),201)
            self.assertEqual(next_version["version_no"],2)
            plain_stages=[{k:v for k,v in stage.items() if k!="equipment_requirement"} for stage in body["stages"]]
            next_path=base+f"/profiles/{next_version['id']}"
            check(client.put(next_path,headers=headers,json={**next_draft,"stages":plain_stages,"revision":1}))
            check(client.post(next_path+"/publish",headers=headers,json={"revision":2}))
            opening=check(client.post("/api/v1/inventory/lots/opening",headers={**headers,"Idempotency-Key":"synthetic-b5-stock"},
                json={"material_id":material,"location_id":location["id"],"quantity":"100","unit":"m",
                      "unit_cost":"30","evidence":"Synthetic count"}),201)
            start=(datetime.now(timezone.utc)+timedelta(days=1)).replace(hour=4,minute=0,second=0,microsecond=0)
            with self.connect() as db:
                actor=db.execute("SELECT id FROM users WHERE email=%s",(email,)).fetchone()[0]
                db.execute("""INSERT INTO cash_entries(shg_id,kind,amount,verified_by,evidence_ref)
                    VALUES(%s,'opening',10000,%s,'Synthetic B5 opening')""",(shg,actor))
                member=db.execute("""INSERT INTO members(shg_id,name,work_mode)
                    VALUES(%s,'Synthetic stitcher','home') RETURNING id""",(shg,)).fetchone()[0]
                worker=db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
                db.execute("""INSERT INTO worker_memberships(worker_id,shg_id,member_id,verified_by)
                    VALUES(%s,%s,%s,%s)""",(worker,shg,member,actor))
                db.execute("INSERT INTO member_skills(member_id,skill_name) VALUES(%s,'Stitching')",(member,))
                db.execute("""INSERT INTO worker_daily_participation(worker_id,shg_id,member_id,work_date,state,confirmed_minutes,recorded_by)
                    VALUES(%s,%s,%s,%s,'join',480,%s)""",(worker,shg,member,start.date(),actor))
                db.execute("""INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
                    VALUES(%s,%s,%s+interval '8 hours',8,'confirmed',%s,now())""",(member,start,start,actor))
            ready_item={**item,"version_id":next_version["id"],"offered_price":"100"}
            ready=write("POST",planned,{**order_body,"items":[ready_item,ready_item]},"b5-ready-draft",201)
            ready_path=f"{planned}/{ready['id']}"
            write("POST",ready_path+"/quotes",{"revision":1},"b5-ready-quote",201)
            ready_evaluation=write("POST",ready_path+"/evaluations",{"quote_revision":1},"b5-ready-plan",201)
            ready_snapshot=ready_evaluation["snapshot"]
            self.assertEqual(ready_snapshot["verdict"],"PROVEN_FEASIBLE")
            self.assertEqual(len(ready_snapshot["schedule"]),4)
            self.assertEqual(len(ready_snapshot["material_requirements"]),1)
            preflight=check(client.post(ready_path+"/confirm",headers=headers,
                json={"evaluation_revision":ready_evaluation["revision"],"fingerprint":ready_snapshot["fingerprint"]}),409)
            self.assertEqual(preflight["detail"]["code"],"initial_compensation_approval_required")
            check(client.post(f"/api/v1/inventory/lots/{opening['lot_id']}/adjustments",
                headers={**headers,"Idempotency-Key":"synthetic-b5-correction"},
                json={"quantity":"1","unit":"m","direction":"increase","reason":"Synthetic corrected count"}),201)
            stale=check(client.post(ready_path+"/confirm",headers=headers,
                json={"evaluation_revision":ready_evaluation["revision"],"fingerprint":ready_snapshot["fingerprint"]}),409)
            self.assertEqual(stale["detail"]["code"],"stale_evaluation")
            self.assertEqual(check(client.get(ready_path,headers=headers))["status"],"draft")

            check(client.put(product_path+f"/variants/{variant['id']}/status",headers=headers,json={"active":False}))
            check(client.put(product_path+"/status",headers=headers,json={"active":False}))
            old=check(client.get(path,headers=headers))
            self.assertEqual(old["stages"][0]["proposed_pay"]["rate"],"12")
            self.assertIsNone(old["stages"][0]["default_pay_rate"])
        with self.connect("YUKTI_RUNTIME_TEST_URL") as db:
            db.execute("SELECT set_config('yuktiflow.shg_id',%s,true)",(str(shg),))
            with self.assertRaises(psycopg.errors.CheckViolation):
                with db.transaction():
                    db.execute("UPDATE orders SET planning_location_id=NULL WHERE id=%s",(order["id"],))
            with self.assertRaises(psycopg.errors.CheckViolation):
                with db.transaction():
                    db.execute("UPDATE orders SET status='checked' WHERE id=%s",(order["id"],))
            for sql in ("UPDATE product_versions SET target_margin=.3 WHERE id=%s",
                        "DELETE FROM bom_items WHERE product_version_id=%s"):
                with self.assertRaises((psycopg.errors.RaiseException,psycopg.errors.CheckViolation)):
                    with db.transaction():
                        db.execute(sql,(version,))
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM financial_policies WHERE shg_id=%s",(shg,)).fetchone()[0],0)
