import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date,timedelta
from decimal import Decimal
from unittest import TestCase,skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend_pg.main import create_app
from backend_pg.core.security import Sessions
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
            writer_args=(ready["id"],ready_evaluation["revision"],ready_snapshot["fingerprint"])
            writer_sql="SELECT yf30_write_inventory(%s,%s,%s)"
            stage_sql="SELECT yf32_stage_resources(%s,%s,%s)"
            with self.connect("YUKTI_RUNTIME_TEST_URL") as db:
                db.execute("SELECT set_config('yuktiflow.shg_id',%s,true),set_config('yuktiflow.actor_id',%s,true)",
                           (str(shg),str(actor)))
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with db.transaction():
                        db.execute(writer_sql,writer_args)
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with db.transaction():
                        db.execute(stage_sql,writer_args)
                with self.assertRaises(psycopg.errors.CheckViolation):
                    with db.transaction():
                        db.execute("""INSERT INTO material_reservations(shg_id,order_id,order_item_id,
                            material_id,qty_reserved,needed_from,needed_until,created_by)
                            VALUES(%s,%s,%s,%s,1,now(),now()+interval '1 day',%s)""",
                            (shg,ready["id"],ready["items"][1]["id"],material,actor))
            with self.connect() as db:
                try:
                    db.execute("SELECT set_config('yuktiflow.shg_id',%s,true),set_config('yuktiflow.actor_id',%s,true)",
                               (str(shg),str(actor)))
                    db.execute(stage_sql,writer_args)
                    self.assertEqual(db.execute("SELECT count(*) FROM cash_commitments WHERE shg_id=%s AND evidence_ref=%s",
                                                (shg,f"planned-order:{ready['id']}")).fetchone()[0],1)
                    self.assertEqual(db.execute("""SELECT count(*) FROM production_batches b JOIN order_items i
                        ON i.id=b.order_item_id WHERE i.order_id=%s""",(ready["id"],)).fetchone()[0],2)
                    self.assertEqual(db.execute("SELECT count(*) FROM order_commitment_proofs WHERE order_id=%s",
                                                (ready["id"],)).fetchone()[0],2)
                    self.assertEqual(db.execute("""SELECT count(*) FROM material_lot_commitments c
                        JOIN material_reservations r ON r.id=c.reservation_id WHERE r.order_id=%s""",
                        (ready["id"],)).fetchone()[0],2)
                    with self.assertRaises(psycopg.Error):
                        with db.transaction():
                            db.execute(writer_sql,writer_args)
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        with db.transaction():
                            db.execute("SET CONSTRAINTS yf30_raw_requires_confirmation IMMEDIATE")
                finally:
                    db.rollback()
            with self.connect() as db:
                try:
                    db.execute("SELECT set_config('yuktiflow.shg_id',%s,true),set_config('yuktiflow.actor_id',%s,true)",
                               (str(shg),str(actor)))
                    db.execute("SELECT set_config('yuktiflow.test_item',%s,true)",(str(ready["items"][1]["id"]),))
                    db.execute("""CREATE FUNCTION pg_temp.reject_second_item() RETURNS trigger LANGUAGE plpgsql AS $$
                        BEGIN IF NEW.order_item_id=current_setting('yuktiflow.test_item')::bigint THEN
                            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Synthetic failure after first line';
                        END IF; RETURN NEW; END $$""")
                    db.execute("""CREATE TRIGGER test_second_item BEFORE INSERT ON order_commitment_proofs
                        FOR EACH ROW EXECUTE FUNCTION pg_temp.reject_second_item()""")
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        with db.transaction():
                            db.execute(writer_sql,writer_args)
                    self.assertEqual(db.execute("SELECT count(*) FROM material_reservations WHERE order_id=%s",
                                                (ready["id"],)).fetchone()[0],0)
                    self.assertEqual(db.execute("SELECT count(*) FROM order_commitment_proofs WHERE order_id=%s",
                                                (ready["id"],)).fetchone()[0],0)
                finally:
                    db.rollback()

            preflight=check(client.post(ready_path+"/confirm",headers=headers,
                json={"evaluation_revision":ready_evaluation["revision"],"fingerprint":ready_snapshot["fingerprint"]}),409)
            self.assertEqual(preflight["detail"]["code"],"initial_compensation_approval_required")
            active_slots=[slot for slot in ready_snapshot["schedule"] if slot["member"] is not None]
            reasons=ready_snapshot["allocation_reasons"]
            self.assertEqual(set(reasons),{slot["stage"] for slot in active_slots})
            self.assertTrue(active_slots)
            for slot in active_slots:
                reason=reasons[slot["stage"]]
                self.assertGreater(reason["assigned_quantity"],0)
                self.assertGreater(Decimal(reason["assigned_minutes"]),0)
                self.assertGreaterEqual(Decimal(reason["remaining_daily_minutes"]),0)
                self.assertEqual(reason["earnings_status"],"ESTIMATE_FROM_PROPOSED_RATE")
            pay_path="/api/v1/initial-pay/approvals"
            active_task=next(stage for stage in check(client.get(next_path,headers=headers))["stages"]
                             if stage["kind"]=="active")
            pay={"task_id":active_task["id"],"policy_version":1}
            check(client.post(pay_path,headers=headers,json=pay),409)
            check(client.post(pay_path,headers=headers,json={**pay,"rate":"999"}),422)
            voter_email=f"b53-voter-{uuid4().hex}@synthetic.invalid"
            with self.connect() as db:
                voter=db.execute("""INSERT INTO users(shg_id,full_name,email,password_hash,role)
                    VALUES(%s,'Synthetic voter',%s,%s,'viewer') RETURNING id""",
                    (shg,voter_email,password_hash("synthetic-b3-password"))).fetchone()[0]
                db.execute("UPDATE members SET user_id=%s WHERE id=%s",(voter,member))
                assisted_member=db.execute("""INSERT INTO members(shg_id,name,work_mode)
                    VALUES(%s,'Synthetic offline voter','home') RETURNING id""",(shg,)).fetchone()[0]
                db.execute("""INSERT INTO financial_policies(shg_id,version,minimum_voters,minimum_yes_fraction,created_by)
                    VALUES(%s,1,2,1,%s)""",(shg,actor))
                db.execute("""INSERT INTO initial_pay_electorates(shg_id,policy_version,eligible_members,resolution_reference)
                    VALUES(%s,1,%s,'Synthetic configuration resolution')""",(shg,[member,assisted_member]))
            approval=check(client.post(pay_path,headers=headers,json=pay),201)["id"]
            self.assertEqual(check(client.post(pay_path,headers=headers,json=pay),201)["id"],approval)
            viewer=login(voter_email)
            listed=check(client.get("/api/v1/me/initial-pay/approvals",headers=viewer))
            self.assertEqual(listed[0]["id"],approval)
            self.assertEqual(check(client.get(pay_path,headers=foreign)),[])
            direct=f"/api/v1/me/initial-pay/approvals/{approval}/vote"
            assisted=f"{pay_path}/{approval}/assisted-vote"
            self.assertFalse(check(client.post(direct,headers=viewer,json={"approves":True}))["approved"])
            check(client.post(assisted,headers=headers,json={"approves":True,"member_id":assisted_member}),422)
            check(client.post(assisted,headers=foreign,json={"approves":True,"member_id":assisted_member,
                 "evidence":"Synthetic unauthorized attempt"}),404)
            self.assertTrue(check(client.post(assisted,headers=headers,json={"approves":True,
                "member_id":assisted_member,"evidence":"Synthetic signed ballot witnessed by leader"}))["approved"])
            self.assertTrue(check(client.post(direct,headers=viewer,json={"approves":True}))["approved"])
            check(client.post(direct,headers=viewer,json={"approves":False}),409)
            approved=check(client.get(pay_path,headers=headers))[0]
            self.assertEqual(approved["terms"],active_task["proposed_pay"])
            self.assertIsNotNone(approved["approved_at"])
            with self.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM payout_proposals WHERE shg_id=%s",(shg,)).fetchone()[0],0)
            preflight=check(client.post(ready_path+"/confirm",headers=headers,
                json={"evaluation_revision":ready_evaluation["revision"],"fingerprint":ready_snapshot["fingerprint"]}),409)
            self.assertEqual(preflight["detail"]["code"],"atomic_commitment_not_enabled")

            simple=check(client.post(versions,headers=headers,json=draft),201)
            simple_path=base+f"/profiles/{simple['id']}"
            simple_stage={**body["stages"][0],"equipment_requirement":None}
            check(client.put(simple_path,headers=headers,json={**body,"stages":[simple_stage]}))
            check(client.post(simple_path+"/publish",headers=headers,json={"revision":2}))
            simple_task=check(client.get(simple_path,headers=headers))["stages"][0]
            simple_approval=check(client.post(pay_path,headers=headers,
                json={"task_id":simple_task["id"],"policy_version":1}),201)["id"]
            check(client.post(f"/api/v1/me/initial-pay/approvals/{simple_approval}/vote",headers=viewer,
                json={"approves":True}))
            self.assertTrue(check(client.post(f"{pay_path}/{simple_approval}/assisted-vote",headers=headers,
                json={"approves":True,"member_id":assisted_member,"evidence":"Synthetic witnessed group ballot"}))["approved"])
            simple_order=write("POST",planned,{**order_body,"items":[{**ready_item,"version_id":simple["id"]}]},
                               "b53-simple-order",201)
            simple_order_path=f"{planned}/{simple_order['id']}"
            write("POST",simple_order_path+"/quotes",{"revision":1},"b53-simple-quote",201)
            assessed=write("POST",simple_order_path+"/evaluations",{"quote_revision":1},"b53-simple-eval",201)
            self.assertEqual(assessed["snapshot"]["verdict"],"PROVEN_FEASIBLE")
            confirm_body={"evaluation_revision":assessed["revision"],"fingerprint":assessed["snapshot"]["fingerprint"]}
            rival=write("POST",planned,{**order_body,"items":[{**ready_item,"version_id":simple["id"]}]},
                        "b10-rival-order",201)
            rival_path=f"{planned}/{rival['id']}"
            write("POST",rival_path+"/quotes",{"revision":1},"b10-rival-quote",201)
            rival_eval=write("POST",rival_path+"/evaluations",{"quote_revision":1},"b10-rival-eval",201)
            attempts=[(simple_order,simple_order_path,confirm_body,"b53-simple-confirm"),
                      (rival,rival_path,{"evaluation_revision":rival_eval["revision"],
                        "fingerprint":rival_eval["snapshot"]["fingerprint"]},"b10-rival-confirm")]
            def confirm_request(entry):
                _,path,body,key=entry
                return client.post(path+"/confirm",headers={**headers,"Idempotency-Key":key},json=body)
            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(confirm_request,attempts))
            self.assertCountEqual([response.status_code for response in responses],[200,409])
            winner=next(i for i,response in enumerate(responses) if response.status_code==200)
            confirmation=responses[winner].json()
            simple_order,simple_order_path,confirm_body,confirm_key=attempts[winner]
            self.assertEqual(write("POST",simple_order_path+"/confirm",confirm_body,confirm_key,200),confirmation)
            self.assertEqual(check(client.get(attempts[1-winner][1],headers=headers))["status"],"draft")
            offer=confirmation["offer_id"]
            competing=write("POST",planned,{**order_body,"items":[{**ready_item,"version_id":simple["id"]}]},
                            "b53-competing-order",201)
            competing_path=f"{planned}/{competing['id']}"
            write("POST",competing_path+"/quotes",{"revision":1},"b53-competing-quote",201)
            competing_eval=write("POST",competing_path+"/evaluations",{"quote_revision":1},"b53-competing-eval",201)
            conflict=write("POST",competing_path+"/confirm",{"evaluation_revision":competing_eval["revision"],
                "fingerprint":competing_eval["snapshot"]["fingerprint"]},"b53-competing-confirm",409)
            self.assertEqual(conflict["detail"]["code"],"commitment_conflict")
            with self.connect() as db:
                oid=competing["id"]
                self.assertEqual(db.execute("SELECT status FROM orders WHERE id=%s",(oid,)).fetchone()[0],"draft")
                self.assertEqual(db.execute("SELECT count(*) FROM material_reservations WHERE order_id=%s",(oid,)).fetchone()[0],0)
                self.assertEqual(db.execute("SELECT count(*) FROM production_batches b JOIN order_items i ON i.id=b.order_item_id "
                    "WHERE i.order_id=%s",(oid,)).fetchone()[0],0)
                self.assertEqual(db.execute("SELECT count(*) FROM cash_commitments WHERE shg_id=%s AND evidence_ref=%s",
                    (shg,f"planned-order:{oid}")).fetchone()[0],0)
            self.assertIn(offer,[row["id"] for row in check(client.get("/api/v1/me/work-offers",headers=viewer))])
            check(client.post(f"/api/v1/members/{member}/work-offers/{offer}/accept",headers=foreign,
                json={"evidence":"Synthetic foreign attempt"}),404)
            accept_path=f"/api/v1/me/work-offers/{offer}/accept"
            accepted=check(client.post(accept_path,headers=viewer))
            self.assertEqual(check(client.post(accept_path,headers=viewer)),accepted)
            work_path=f"/api/v1/me/work/{accepted['allocation_id']}"
            self.assertEqual(Decimal(check(client.get(work_path,headers=viewer))["pay_rate"]),Decimal("12"))
            progress_path=f"/api/v1/production/orders/{simple_order['id']}/progress"
            def scan():
                return check(client.get(progress_path,headers=headers))["risks"]
            check(client.get(progress_path,headers=foreign),404)
            self.assertEqual(scan(),[])
            slot=assessed["snapshot"]["schedule"][0]
            participation_path=f"/api/v1/members/{member}/participation"
            participation={"work_date":slot["day"],"source":"direct","evidence":"Synthetic member availability response"}
            check(client.put(participation_path,headers=viewer,json={**participation,"state":"not_join"}))
            risks=scan()
            self.assertEqual([risk["cause"] for risk in risks],["member_unavailable"])
            self.assertEqual(risks,scan())
            check(client.put(participation_path,headers=viewer,
                json={**participation,"state":"join","confirmed_minutes":480}))
            self.assertEqual(scan(),[])

            with self.connect() as db:
                reservation,lot_id,held=db.execute("""
                    SELECT r.id,c.lot_id,c.quantity FROM material_reservations r
                    JOIN material_lot_commitments c ON c.reservation_id=r.id WHERE r.order_id=%s
                """,(simple_order["id"],)).fetchone()
            write("POST",f"/api/v1/inventory/lots/{lot_id}/release",{"reservation_id":reservation,
                "quantity":str(held),"unit":"m","reason":"Synthetic release of unusable work stock"},"b6-risk-release",201)
            with self.connect() as db:
                available_stock=db.execute("SELECT balance FROM v_lot_balance WHERE id=%s",(lot_id,)).fetchone()[0]
            write("POST",f"/api/v1/inventory/lots/{lot_id}/adjustments",{"quantity":str(available_stock),
                "unit":"m","direction":"damage","reason":"Synthetic stock damaged"},"b6-risk-damage",201)
            risks=scan()
            self.assertEqual([risk["cause"] for risk in risks],["material_shortage"])
            self.assertEqual(risks,scan())
            write("POST",f"/api/v1/inventory/lots/{lot_id}/adjustments",{"quantity":str(available_stock),
                "unit":"m","direction":"increase","reason":"Synthetic replacement stock verified"},"b6-risk-replacement",201)
            self.assertEqual(scan(),[])
            overdue=datetime.fromisoformat(slot["ends"])+timedelta(seconds=1)
            with patch("backend_pg.api.production.risk_clock",return_value=overdue):
                self.assertIn("work_overdue",[risk["cause"] for risk in scan()])

            report=check(client.post(work_path+"/production",headers={**viewer,"Idempotency-Key":"b53-simple-production"},
                json={"batch_id":accepted["batch_id"],"mode":"complete"}),201)
            with patch("backend_pg.api.production.risk_clock",return_value=overdue):
                self.assertNotIn("work_overdue",[risk["cause"] for risk in scan()])
            collection=write("POST",f"/api/v1/production/reports/{report['id']}/collections",
                {"quantity":report["quantity"]},"b6-risk-collection",201)
            quality_path=f"/api/v1/production/collections/{collection['id']}/inspections"
            inspection=write("POST",quality_path,{"accepted":1,"rejected":1,"rework":2,
                "reason":"Synthetic seam defects"},"b6-risk-inspection",201)
            self.assertEqual([risk["cause"] for risk in scan()],["quality_failure"])
            reinspected=write("POST",quality_path,{"accepted":2,"rejected":0,"rework":0,
                "reinspection_of_id":inspection["id"],"reason":"Synthetic repaired seams approved"},"b6-risk-reinspect",201)
            self.assertEqual(scan(),[])

            verify_path=f"/api/v1/earnings/inspections/{inspection['id']}/verify"
            earning=check(client.post(verify_path,headers=headers))["earning_id"]
            self.assertEqual(check(client.post(verify_path,headers=headers))["earning_id"],earning)
            check(client.post(verify_path,headers=viewer),403)
            proposal_body={"earning_id":earning,"policy_version":1}
            payout=check(client.post("/api/v1/payouts/proposals",headers=headers,json=proposal_body))
            self.assertEqual(check(client.post("/api/v1/payouts/proposals",headers=headers,json=proposal_body)),payout)
            proposal_id=payout["proposal_id"]
            approve_path=f"/api/v1/payouts/proposals/{proposal_id}/approve"
            resolution={"resolution":"Synthetic collective resolution B7"}
            check(client.post(approve_path,headers=headers,json=resolution),409)
            payment_path=f"/api/v1/payouts/items/{payout['item_id']}/payments"
            partial={"amount":"5.00","method":"cash","reference":f"synthetic-cash-{earning}"}
            write("POST",payment_path,partial,"b7-cash-payment",409)
            vote_path=f"/api/v1/me/payouts/proposals/{proposal_id}/vote"
            assisted_path=f"/api/v1/payouts/proposals/{proposal_id}/members/{assisted_member}/vote"
            ballot={"approves":True,"evidence":"Synthetic member ballot witnessed by coordinator"}
            check(client.post(assisted_path,headers=foreign,json=ballot),404)
            check(client.post(vote_path,headers=viewer,json={"approves":True}))
            check(client.post(vote_path,headers=viewer,json={"approves":True}))
            check(client.post(vote_path,headers=viewer,json={"approves":False}),409)
            check(client.post(approve_path,headers=headers,json=resolution),409)
            check(client.post(assisted_path,headers=headers,json=ballot))
            check(client.post(approve_path,headers=headers,json=resolution))
            write("POST",payment_path,{**partial,"reference":"Synthetic B5 opening"},"b7-cross-source-ref",409)
            transfer=write("POST",payment_path,partial,"b7-cash-payment",200)
            self.assertEqual(write("POST",payment_path,partial,"b7-cash-payment",200),transfer)
            write("POST",payment_path,partial,"b7-duplicate-external-ref",409)
            statement=check(client.get("/api/v1/me/earnings",headers=viewer))
            self.assertEqual(tuple(Decimal(statement[key]) for key in ("expected","verified","paid","outstanding")),
                             (Decimal(48),Decimal(12),Decimal(5),Decimal(7)))
            check(client.get("/api/v1/me/earnings",headers=foreign),403)
            response_path=f"/api/v1/me/payments/{transfer['payment_id']}/response"
            other_member_email=f"b7-private-{uuid4().hex}@synthetic.invalid"
            with self.connect() as db:
                other_user=db.execute("""INSERT INTO users(shg_id,full_name,email,password_hash,role)
                    VALUES(%s,'Synthetic second member',%s,%s,'viewer') RETURNING id""",
                    (shg,other_member_email,password_hash("synthetic-b3-password"))).fetchone()[0]
                db.execute("UPDATE members SET user_id=%s WHERE id=%s",(other_user,assisted_member))
                other_worker=db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
                db.execute("""INSERT INTO worker_memberships(worker_id,shg_id,member_id,verified_by)
                    VALUES(%s,%s,%s,%s)""",(other_worker,shg,assisted_member,actor))
            other_viewer=login(other_member_email)
            self.assertEqual(check(client.get("/api/v1/me/earnings",headers=other_viewer))["payments"],[])
            check(client.post(response_path,headers=other_viewer,json={"decision":"acknowledged"}),404)
            check(client.post(response_path,headers=viewer,json={"decision":"acknowledged"}))
            def settle(number):
                return client.post(payment_path,headers={**headers,"Idempotency-Key":f"b7-concurrent-{number}"},
                    json={"amount":"7.00","method":"upi","reference":f"synthetic-upi-{earning}-{number}"})
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertCountEqual([r.status_code for r in pool.map(settle,range(2))],[200,409])
            statement=check(client.get("/api/v1/me/earnings",headers=viewer))
            self.assertEqual(Decimal(statement["outstanding"]),0)
            self.assertEqual(len(statement["payments"]),2)
            upi=next(payment for payment in statement["payments"] if payment["method"]=="upi")
            check(client.post(f"/api/v1/me/payments/{upi['id']}/response",headers=viewer,
                json={"decision":"disputed","evidence":"Synthetic member requests payment verification"}))

            recovery_order=write("POST",planned,{**order_body,"items":[{**ready_item,"version_id":simple["id"]}]},
                                 "b8-order",201)
            recovery_order_path=f"{planned}/{recovery_order['id']}"
            write("POST",recovery_order_path+"/quotes",{"revision":1},"b8-quote",201)
            recovery_eval=write("POST",recovery_order_path+"/evaluations",{"quote_revision":1},"b8-evaluate",201)
            clock=[1000]
            app.state.tool_sessions=Sessions(lifetime=300,clock=lambda:clock[0])
            def tool_login(coordinator_headers,tools):
                token=check(client.post("/api/v1/agent-access/token",headers=coordinator_headers,json={"tools":tools}))
                return {"Authorization":"Bearer "+token["access_token"]}
            methods=tool_login(headers,["catalogue","fair_price","feasibility"])
            gateway="/api/v1/agent-tools"
            catalogue=check(client.get(gateway+"/catalogue",headers=methods))
            self.assertIn(simple["id"],[row["version_id"] for row in catalogue])
            self.assertEqual(check(client.get(gateway+f"/catalogue/{simple['id']}",headers=methods))["stages"][0]["name"],"Stitch")
            self.assertGreater(Decimal(check(client.post(gateway+"/fair-price",headers=methods,
                json={"version_id":simple["id"],"quantity":3,"offered":"100"}))["minimum_price"]),0)
            self.assertEqual(check(client.post(gateway+f"/orders/{recovery_order['id']}/feasibility",headers=methods,
                json={"quote_revision":1}))["verdict"],"PROVEN_FEASIBLE")
            recovery_confirmed=write("POST",recovery_order_path+"/confirm",{"evaluation_revision":recovery_eval["revision"],
                "fingerprint":recovery_eval["snapshot"]["fingerprint"]},"b8-confirm",200)
            def recovery_materials():
                with self.connect() as db:
                    return db.execute("""SELECT r.id,c.lot_id,r.qty_reserved,c.remaining,b.balance
                        FROM material_reservations r JOIN v_lot_claim_balance c ON c.reservation_id=r.id
                        JOIN v_lot_balance b ON b.id=c.lot_id WHERE r.order_id=%s ORDER BY r.id,c.lot_id""",
                        (recovery_order["id"],)).fetchall()
            material_commitment=recovery_materials()
            self.assertTrue(material_commitment)
            source=check(client.post(f"/api/v1/me/work-offers/{recovery_confirmed['offer_id']}/accept",headers=viewer))
            source_report_path=f"/api/v1/me/work/{source['allocation_id']}/production"
            def partial_source(key):
                return check(client.post(source_report_path,headers={**viewer,"Idempotency-Key":key},
                    json={"batch_id":source["batch_id"],"mode":"incremental","quantity":"1"}),201)
            first_source=partial_source("b8-source-partial")
            first_collection=write("POST",f"/api/v1/production/reports/{first_source['id']}/collections",
                {"quantity":1},"b8-early-collection",201)
            first_inspection=write("POST",f"/api/v1/production/collections/{first_collection['id']}/inspections",
                {"accepted":1,"rejected":0,"rework":0},"b8-early-inspection",201)
            original_verify=f"/api/v1/earnings/inspections/{first_inspection['id']}/verify"
            original_earning=check(client.post(original_verify,headers=headers))
            recovery_slot=recovery_eval["snapshot"]["schedule"][0]
            check(client.put(participation_path,headers=viewer,json={**participation,"work_date":recovery_slot["day"],"state":"not_join"}))
            recovery_progress=f"/api/v1/production/orders/{recovery_order['id']}/progress"
            self.assertIn("member_unavailable",[risk["cause"] for risk in check(client.get(recovery_progress,headers=headers))["risks"]])
            sim_path=f"/api/v1/production/orders/{recovery_order['id']}/recovery/simulations"
            def simulate():
                return check(client.post(sim_path,headers=headers,params={"allocation_id":source["allocation_id"]}))
            self.assertEqual(simulate()["alternatives"],[])
            check(client.post(sim_path,headers=foreign,params={"allocation_id":source["allocation_id"]}),404)
            replacement_email=f"b8-replacement-{uuid4().hex}@synthetic.invalid"
            with self.connect() as db:
                replacement_user=db.execute("""INSERT INTO users(shg_id,full_name,email,password_hash,role)
                    VALUES(%s,'Synthetic replacement',%s,%s,'viewer') RETURNING id""",
                    (shg,replacement_email,password_hash("synthetic-b3-password"))).fetchone()[0]
                replacement_member=db.execute("""INSERT INTO members(shg_id,name,work_mode,user_id)
                    VALUES(%s,'Synthetic replacement','home',%s) RETURNING id""",(shg,replacement_user)).fetchone()[0]
                replacement_worker=db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
                db.execute("INSERT INTO worker_memberships(worker_id,shg_id,member_id,verified_by) VALUES(%s,%s,%s,%s)",
                    (replacement_worker,shg,replacement_member,actor))
                db.execute("INSERT INTO member_skills(member_id,skill_name) VALUES(%s,'Stitching')",(replacement_member,))
                db.execute("""INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
                    SELECT %s,start_at,end_at,hours,status,confirmed_by,confirmed_at FROM member_availability
                    WHERE id=(SELECT availability_id FROM work_allocations WHERE id=%s)""",(replacement_member,source["allocation_id"]))
            replacement_viewer=login(replacement_email)
            replacement_availability={"work_date":recovery_slot["day"],"source":"direct","state":"join",
                                      "evidence":"Synthetic replacement availability"}
            replacement_participation=f"/api/v1/members/{replacement_member}/participation"
            check(client.put(replacement_participation,headers=replacement_viewer,
                json={**replacement_availability,"confirmed_minutes":15}))
            self.assertEqual(simulate()["alternatives"][0]["feasibility"],"infeasible")
            check(client.put(replacement_participation,headers=replacement_viewer,
                json={**replacement_availability,"confirmed_minutes":480}))
            agent=tool_login(headers,["progress","recovery_preview"])
            foreign_agent=tool_login(foreign,["progress","recovery_preview"])
            progress_tool=gateway+f"/orders/{recovery_order['id']}/progress"
            preview_tool=gateway+f"/orders/{recovery_order['id']}/recovery-preview"
            agent_risks=check(client.get(progress_tool,headers=agent))["risks"]
            withdrawal=next(risk for risk in agent_risks if risk["cause"]=="member_unavailable")
            self.assertEqual(withdrawal["allocation_id"],source["allocation_id"])
            self.assertNotIn("member_id",withdrawal)
            check(client.get(progress_tool,headers=foreign_agent),404)
            check(client.get(progress_tool,headers=headers),401)
            check(client.get(gateway+"/catalogue",headers=agent),403)
            check(client.get("/api/v1/auth/me",headers=agent),401)
            check(client.post("/api/v1/agent-access/token",headers=agent,json={"tools":["progress"]}),401)
            check(client.post("/api/v1/agent-access/token",headers=headers,json={"tools":["execute"]}),422)
            check(client.post(preview_tool,headers=agent,json={"allocation_id":0}),422)
            check(client.post(preview_tool,headers=agent,json={"allocation_id":source["allocation_id"],"shg_id":shg}),422)
            check(client.post(preview_tool,headers=foreign_agent,json={"allocation_id":source["allocation_id"]}),404)
            def state_counts():
                with self.connect() as db:
                    return [db.execute(f"SELECT count(*) FROM {table} WHERE shg_id=%s",(shg,)).fetchone()[0]
                            for table in ("recovery_plans","recovery_candidates","work_allocations","material_reservations",
                                          "cash_commitments","business_events","audit_events")]
            before=state_counts()
            preview=check(client.post(preview_tool,headers=agent,json={"allocation_id":source["allocation_id"]}))
            self.assertTrue(preview["preview_only"])
            self.assertEqual(preview["alternatives"][0]["feasibility"],"feasible")
            self.assertNotIn("member",preview["alternatives"][0])
            self.assertEqual(state_counts(),before)
            spec=check(client.get(gateway+"/openapi.json"))
            self.assertEqual(len(spec["paths"]),6)
            self.assertTrue(all("execute" not in path and "confirm" not in path for path in spec["paths"]))
            clock[0]+=301
            check(client.get(progress_tool,headers=agent),401)
            stale_candidate=simulate()["alternatives"][0]
            def candidate_path(candidate):
                return f"/api/v1/me/recovery/candidates/{candidate['id']}"
            def give_consent(candidate):
                check(client.get(candidate_path(candidate),headers=viewer))
                for member_headers in (viewer,replacement_viewer):
                    check(client.post(candidate_path(candidate)+"/consent",headers=member_headers,
                        json={"reference":"Synthetic member confirms displayed transfer"}))
            def execute_recovery(candidate,key,status):
                return write("POST",f"/api/v1/recovery/candidates/{candidate['id']}/execute",
                    {"reference":"Synthetic coordinator approval"},key,status)
            execute_recovery(stale_candidate,"b8-needs-consent",409)
            give_consent(stale_candidate)
            second_source=partial_source("b8-source-advanced")
            execute_recovery(stale_candidate,"b8-stale-candidate",409)
            fresh=simulate()["alternatives"][0]
            self.assertEqual(fresh["quantity"],2)
            give_consent(fresh)
            with self.connect() as db:
                db.execute("""CREATE FUNCTION public.b8_test_fail() RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN IF NEW.pay_agreed_note LIKE 'Recovery consent %' THEN
                        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Synthetic rollback test';
                    END IF; RETURN NEW; END $$""")
                db.execute("""CREATE TRIGGER b8_test_fail BEFORE INSERT ON work_allocations
                    FOR EACH ROW EXECUTE FUNCTION public.b8_test_fail()""")
            try:
                execute_recovery(fresh,"b8-atomic-execution",409)
                self.assertEqual(check(client.get(f"/api/v1/me/work/{source['allocation_id']}",headers=viewer))["status"],"planned")
            finally:
                with self.connect() as db:
                    db.execute("DROP TRIGGER b8_test_fail ON work_allocations")
                    db.execute("DROP FUNCTION public.b8_test_fail()")
            recovered=execute_recovery(fresh,"b8-atomic-execution",200)
            self.assertEqual(execute_recovery(fresh,"b8-atomic-execution",200),recovered)
            execute_recovery(fresh,"b8-different-execution",409)
            final_report=check(client.post(f"/api/v1/me/work/{recovered['allocation_id']}/production",
                headers={**replacement_viewer,"Idempotency-Key":"b8-final-production"},
                json={"batch_id":recovered["batch_id"],"mode":"complete"}),201)
            self.assertEqual(final_report["quantity"],2)
            recovered_earnings=[(original_earning,viewer,"12.00")]
            for output,owner,expected in ((second_source,viewer,"12.00"),(final_report,replacement_viewer,"24.00")):
                physical=write("POST",f"/api/v1/production/reports/{output['id']}/collections",
                    {"quantity":output["quantity"]},f"b8-collect-{output['id']}",201)
                verified_inspection=write("POST",f"/api/v1/production/collections/{physical['id']}/inspections",
                    {"accepted":output["quantity"],"rejected":0,"rework":0},f"b8-inspect-{output['id']}",201)
                posted=check(client.post(f"/api/v1/earnings/inspections/{verified_inspection['id']}/verify",headers=headers))
                recovered_earnings.append((posted,owner,expected))
            self.assertEqual(check(client.get(recovery_progress,headers=headers))["items"][0]["accepted"],4)
            self.assertEqual(check(client.post(original_verify,headers=headers)),original_earning)
            self.assertEqual(recovery_materials(),material_commitment)
            before_cash={}
            with self.connect() as db:
                before_cash=dict(zip(("recorded","available"),db.execute(
                    "SELECT recorded_cash,available_cash FROM v_cash_available WHERE shg_id=%s",(shg,)).fetchone()))
            recovered_payments=[]
            for earning_info,owner,amount in recovered_earnings:
                proposed=check(client.post("/api/v1/payouts/proposals",headers=headers,json={**earning_info,"policy_version":1}))
                self.assertEqual(Decimal(str(proposed["amount"])),Decimal(amount))
                prop=proposed["proposal_id"]
                for voter_headers in (viewer,other_viewer):
                    check(client.post(f"/api/v1/me/payouts/proposals/{prop}/vote",headers=voter_headers,json={"approves":True}))
                check(client.post(f"/api/v1/payouts/proposals/{prop}/approve",headers=headers,json=resolution))
                payment_body={"amount":amount,"method":"upi","reference":f"Synthetic recovered payment {prop}"}
                payment_url=f"/api/v1/payouts/items/{proposed['item_id']}/payments"
                paid=write("POST",payment_url,payment_body,f"b10-recovery-payment-{prop}",200)
                self.assertEqual(write("POST",payment_url,payment_body,f"b10-recovery-payment-{prop}",200),paid)
                recovered_payments.append((paid["payment_id"],owner))
            for payment_id,owner in recovered_payments:
                statement=check(client.get("/api/v1/me/earnings",headers=owner))
                self.assertIn(payment_id,[payment["id"] for payment in statement["payments"]])
                self.assertEqual(Decimal(statement["outstanding"]),0)
            original_statement=check(client.get("/api/v1/me/earnings",headers=viewer))
            replacement_statement=check(client.get("/api/v1/me/earnings",headers=replacement_viewer))
            self.assertEqual(Decimal(original_statement["paid"]),36)
            self.assertEqual(Decimal(replacement_statement["paid"]),24)
            self.assertFalse({p["id"] for p in original_statement["payments"]} &
                             {p["id"] for p in replacement_statement["payments"]})
            with self.connect() as db:
                recorded,available=db.execute("SELECT recorded_cash,available_cash FROM v_cash_available WHERE shg_id=%s",
                    (shg,)).fetchone()
                self.assertEqual(recorded,before_cash["recorded"]-48)
                self.assertEqual(available,before_cash["available"],"Payouts must draw from the order funding hold once")
            second_earning=check(client.post(f"/api/v1/earnings/inspections/{reinspected['id']}/verify",headers=headers))
            second_payout=check(client.post("/api/v1/payouts/proposals",headers=headers,
                json={**second_earning,"policy_version":1}))
            second_id=second_payout["proposal_id"]
            check(client.post(f"/api/v1/me/payouts/proposals/{second_id}/vote",headers=viewer,json={"approves":True}))
            check(client.post(f"/api/v1/payouts/proposals/{second_id}/members/{assisted_member}/vote",
                headers=headers,json=ballot))
            with self.connect() as db:
                db.execute("""INSERT INTO cash_commitments(shg_id,amount,recorded_by,evidence_ref)
                    SELECT shg_id,available_cash,%s,'Synthetic competing cash commitment'
                    FROM v_cash_available WHERE shg_id=%s""",(actor,shg))
            check(client.post(f"/api/v1/payouts/proposals/{second_id}/approve",headers=headers,json=resolution))
            with self.connect() as db:
                self.assertEqual(db.execute("SELECT available_cash FROM v_cash_available WHERE shg_id=%s",
                    (shg,)).fetchone()[0],0)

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
            self.assertEqual(db.execute("SELECT count(*) FROM financial_policies WHERE shg_id=%s",(shg,)).fetchone()[0],1)
