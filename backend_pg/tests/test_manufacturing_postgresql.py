import os
from datetime import date,timedelta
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
            check(client.put(product_path+f"/variants/{variant['id']}/status",headers=headers,json={"active":False}))
            check(client.put(product_path+"/status",headers=headers,json={"active":False}))
            old=check(client.get(path,headers=headers))
            self.assertEqual(old["stages"][0]["proposed_pay"]["rate"],"12")
            self.assertIsNone(old["stages"][0]["default_pay_rate"])
        with self.connect("YUKTI_RUNTIME_TEST_URL") as db:
            db.execute("SELECT set_config('yuktiflow.shg_id',%s,true)",(str(shg),))
            for sql in ("UPDATE product_versions SET target_margin=.3 WHERE id=%s",
                        "DELETE FROM bom_items WHERE product_version_id=%s"):
                with self.assertRaises((psycopg.errors.RaiseException,psycopg.errors.CheckViolation)):
                    with db.transaction():
                        db.execute(sql,(version,))
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM financial_policies WHERE shg_id=%s",(shg,)).fetchone()[0],0)
