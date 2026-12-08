"""B1 acceptance through a separately authenticated PostgreSQL runtime login."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
import secrets
from unittest import TestCase, skipUnless
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend_pg.main import create_app


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST") == "1" and os.getenv("YUKTI_RUNTIME_TEST_URL"),
            "Requires disposable PostgreSQL with the B1 migration and a restricted login")
class OnboardingPostgreSQL(TestCase):
    def owner(self):
        url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def invite(self):
        token = secrets.token_urlsafe(32)
        with self.owner() as db:
            db.execute("""INSERT INTO onboarding_sessions(resume_token_hash,questionnaire_version,expires_at)
                          VALUES (%s,1,now()+interval '1 hour')""",(sha256(token.encode()).digest(),))
        return {"Authorization":"Bearer "+token}

    def client(self):
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            return TestClient(create_app())

    def complete(self, client, invite, name, email):
        base="/api/v1/onboarding"
        self.assertEqual(client.post(base+"/sessions",headers=invite).status_code,200)
        responses={"name":name,"preferred_language":"te","production_modes":["order"],"work_modes":["home"],
                   "product_categories":["Textiles"],"equipment_needed":False,"assisted_access":True}
        saved=client.put(base+"/session/answers",headers=invite,json={"revision":1,"answers":responses})
        self.assertEqual(saved.status_code,200,saved.text)
        return {"revision":saved.json()["revision"],"coordinator_name":"Synthetic coordinator",
                "email":email,"password":"synthetic-b1-password","reviewed":True}

    def test_branch_save_resume_confirm_and_settings(self):
        base="/api/v1/onboarding"
        owner=self.invite()
        other=self.invite()
        email=secrets.token_hex(8)+"@synthetic.invalid"
        with self.client() as client:
            self.assertEqual(client.post(base+"/sessions").status_code,401)
            self.assertEqual(client.post(base+"/sessions",headers={"Authorization":"Bearer "+secrets.token_urlsafe(32)}).status_code,404)
            self.assertEqual(client.get(base+"/session",headers=owner).status_code,404)
            created=client.post(base+"/sessions",headers=owner)
            self.assertEqual(created.status_code,200,created.text)
            self.assertIn("name",created.json()["missing"])
            self.assertEqual(client.get(base+"/session",headers=other).status_code,404)
            self.assertEqual(client.post(base+"/sessions",headers=other).json()["answers"],{})
            request={"revision":1,"coordinator_name":"Synthetic B1 coordinator","email":email,
                     "password":"synthetic-b1-password","reviewed":True}
            self.assertEqual(client.post(base+"/session/confirm",headers=owner,json=request).status_code,422)
            self.assertEqual(client.put(base+"/session/answers",headers=owner,
                json={"revision":1,"answers":{"work_modes":["invalid"]}}).status_code,422)
            partial=client.put(base+"/session/answers",headers=owner,
                json={"revision":1,"answers":{"work_modes":["hybrid"],"equipment_needed":True}})
            self.assertEqual(partial.status_code,200,partial.text)
            self.assertIn("facility_details",partial.json()["missing"])
            self.assertIn("equipment_details",partial.json()["missing"])
            self.assertEqual(client.get(base+"/session",headers=owner).json(),partial.json())
            self.assertNotIn("work_modes",client.get(base+"/session",headers=other).json()["answers"])
            full=client.put(base+"/session/answers",headers=owner,json={"revision":2,"answers":{
                "name":"SYNTHETIC B1 "+email,"preferred_language":"te","production_modes":["order","seasonal"],
                "product_categories":["Textiles"],"facility_details":"Synthetic shared centre",
                "equipment_details":"Synthetic sewing machines","assisted_access":True,"pricing_preference":"undecided"}})
            self.assertEqual(full.status_code,200,full.text)
            self.assertTrue(client.get(base+"/session/review",headers=owner).json()["ready"])
            self.assertEqual(client.put(base+"/session/answers",headers=owner,json={"revision":2,"answers":{}}).status_code,409)
            request["revision"]=3
            confirmed=client.post(base+"/session/confirm",headers=owner,json=request)
            self.assertEqual(confirmed.status_code,200,confirmed.text)
            self.assertEqual(client.post(base+"/session/confirm",headers=owner,json=request).json(),confirmed.json())
            group=confirmed.json()["shg_id"]
            login=client.post("/api/v1/auth/login",json={"email":email,"password":request["password"]})
            self.assertEqual(login.status_code,200,login.text)
            scoped={"Authorization":"Bearer "+login.json()["token"],"X-SHG-ID":"1"}
            profile=client.get("/api/v1/shg",headers=scoped)
            self.assertEqual(profile.json()["id"],group)
            self.assertEqual(client.get("/api/v1/settings",headers=owner).status_code,401)
            self.assertEqual(client.get("/api/v1/settings",headers=scoped).json()["revision"],1)
            self.assertEqual(client.put("/api/v1/settings",headers=scoped,json={
                "revision":1,"operating":{"minimum_voters":1}}).status_code,422)
            self.assertEqual(client.put("/api/v1/settings",headers=scoped,json={
                "revision":1,"shg_id":1,"profile":{"name":"Foreign tenant"}}).status_code,422)
            updated=client.put("/api/v1/settings",headers=scoped,json={
                "revision":1,"profile":{"village":"Synthetic village"},"operating":{"assisted_access":False}})
            self.assertEqual(updated.status_code,200,updated.text)
            self.assertEqual(updated.json()["revision"],2)
            self.assertEqual(updated.json()["profile"]["village"],"Synthetic village")
            self.assertEqual(client.put("/api/v1/settings",headers=scoped,json={"revision":1}).status_code,409)
        with self.owner() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM users WHERE shg_id=%s",(group,)).fetchone()[0],1)
            history=db.execute("""SELECT revision,actor_id,snapshot->>'village' FROM shg_settings_revisions
                                   WHERE shg_id=%s ORDER BY revision""",(group,)).fetchall()
            self.assertEqual([(row[0],row[2]) for row in history],[(1,None),(2,"Synthetic village")])
            self.assertIsNotNone(history[1][1])
            self.assertEqual(db.execute("SELECT count(*) FROM financial_policies WHERE shg_id=%s",(group,)).fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM audit_events WHERE shg_id=%s",(group,)).fetchone()[0],2)

    def test_failed_account_creation_rolls_back_group_and_allows_retry(self):
        invite=self.invite()
        name="Synthetic rollback "+secrets.token_hex(8)
        with self.owner() as db:
            existing=db.execute("SELECT email FROM users ORDER BY id LIMIT 1").fetchone()[0]
        with self.client() as client:
            body=self.complete(client,invite,name,existing)
            result=client.post("/api/v1/onboarding/session/confirm",headers=invite,json=body)
            self.assertEqual(result.status_code,409,result.text)
            with self.owner() as db:
                self.assertFalse(db.execute("SELECT 1 FROM shgs WHERE name=%s",(name,)).fetchone())
            self.assertIsNone(client.get("/api/v1/onboarding/session",headers=invite).json()["shg_id"])
            body["email"]=secrets.token_hex(8)+"@synthetic.invalid"
            retry=client.post("/api/v1/onboarding/session/confirm",headers=invite,json=body)
            self.assertEqual(retry.status_code,200,retry.text)


    def test_concurrent_confirmation_and_restricted_table_access(self):
        invite=self.invite()
        email=secrets.token_hex(8)+"@synthetic.invalid"
        with self.client() as client:
            body=self.complete(client,invite,"Synthetic concurrent onboarding",email)

            def confirm(_):
                result=client.post("/api/v1/onboarding/session/confirm",headers=invite,json=body)
                self.assertEqual(result.status_code,200,result.text)
                return result.json()["shg_id"]

            with ThreadPoolExecutor(max_workers=2) as pool:
                first,second=pool.map(confirm,range(2))
            self.assertEqual(first,second)
        with self.owner() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM users WHERE email=%s",(email,)).fetchone()[0],1)
            self.assertEqual(db.execute("""SELECT count(*) FROM audit_events
                WHERE shg_id=%s AND action='shg.onboarding_confirmed'""",(first,)).fetchone()[0],1)
        runtime=make_url(os.environ["YUKTI_RUNTIME_TEST_URL"]).set(drivername="postgresql")
        with psycopg.connect(runtime.render_as_string(hide_password=False)) as db:
            for sql in ("SELECT * FROM onboarding_sessions", "UPDATE shgs SET settings='{}'",
                        "SELECT yf22_settings_update(1,'{}','{}')"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with db.transaction():
                        db.execute(sql)
