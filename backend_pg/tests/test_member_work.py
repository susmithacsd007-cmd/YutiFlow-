from datetime import timedelta
import os
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend_pg.main import create_app
from stage07_auth import password_hash


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST")=="1" and os.getenv("YUKTI_RUNTIME_TEST_URL"),
            "Requires disposable PostgreSQL and a restricted runtime login")
class MemberWorkTests(TestCase):
    def owner(self):
        url=make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def test_own_task_snapshot_and_response(self):
        with self.owner() as db:
            allocation,member,shg,leader=db.execute("""SELECT w.id,w.member_id,w.shg_id,o.confirmed_by
                FROM work_allocations w JOIN orders o ON o.id=w.order_id WHERE w.status='planned'
                AND o.order_no='DEMO-1' ORDER BY w.id LIMIT 1""").fetchone()
            other,assisted_member=db.execute("""SELECT id,member_id FROM work_allocations
                WHERE shg_id=%s AND member_id<>%s AND status='planned' ORDER BY id LIMIT 1""",(shg,member)).fetchone()
            group_name="Synthetic outside "+uuid4().hex[:10]
            outside=db.execute("INSERT INTO shgs(name) VALUES(%s) RETURNING id",(group_name,)).fetchone()[0]
            outside_email=f"{uuid4().hex}@synthetic.invalid"
            db.execute("""INSERT INTO users(shg_id,email,full_name,password_hash)
                VALUES(%s,%s,'Synthetic outside leader',%s)""",(outside,outside_email,password_hash("synthetic-member-pass")))
            email=f"member-{uuid4().hex}@synthetic.invalid"
            user=db.execute("""INSERT INTO users(shg_id,email,full_name,password_hash,role)
                VALUES(%s,%s,'Synthetic member',%s,'viewer') RETURNING id""",
                (shg,email,password_hash("synthetic-member-pass"))).fetchone()[0]
            db.execute("UPDATE members SET user_id=%s WHERE id=%s",(user,member))
            worker=db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
            db.execute("""INSERT INTO worker_memberships(worker_id,shg_id,member_id,verified_by)
                VALUES(%s,%s,%s,%s) ON CONFLICT(member_id) DO NOTHING""",(worker,shg,member,leader))
            day=db.execute("SELECT current_date").fetchone()[0]+timedelta(days=4)
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            app=create_app()
        with TestClient(app) as client:
            def login(address,password):
                result=client.post("/api/v1/auth/login",json={"email":address,"password":password})
                self.assertEqual(result.status_code,200,result.text)
                return {"Authorization":"Bearer "+result.json()["token"]}
            headers=login(email,"synthetic-member-pass")
            leader_headers=login("coordinator@synthetic.invalid","yukti-demo")
            self.assertEqual(client.get("/api/v1/auth/me",headers=headers).json()["role"],"viewer")
            outside_headers=login(outside_email,"synthetic-member-pass")
            other_assisted=f"/api/v1/members/{assisted_member}/work/{other}/response"
            self.assertEqual(client.get("/api/v1/settings",headers=headers).status_code,403)
            self.assertEqual(client.post(other_assisted,headers=outside_headers,
                json={"decision":"accept","evidence":"Synthetic external attempt"}).status_code,404)
            assisted_result=client.post(other_assisted,headers=leader_headers,
                json={"decision":"accept","evidence":"Synthetic verbal confirmation reference"})
            self.assertEqual(assisted_result.status_code,200,assisted_result.text)
            self.assertEqual(client.get("/api/v1/work",headers=headers).status_code,403)
            self.assertEqual(client.post("/api/v1/work/allocations",headers=headers,json={}).status_code,403)
            self.assertEqual(client.get("/api/v1/me/work",headers=leader_headers).status_code,403)
            self.assertEqual(client.get(f"/api/v1/me/work/{other}",headers=headers).status_code,404)
            detail=f"/api/v1/me/work/{allocation}"
            before=client.get(detail,headers=headers).json()
            self.assertGreater(float(before["expected_earnings"]),0)
            self.assertEqual(client.post(detail+"/response",headers=headers,json={"decision":"accept","pay_rate":999}).status_code,422)
            assisted=f"/api/v1/members/{member}/work/{allocation}/response"
            self.assertEqual(client.post(assisted,headers=headers,json={"decision":"accept","evidence":"Synthetic"}).status_code,403)
            self.assertEqual(client.post(assisted,headers=leader_headers,json={"decision":"accept"}).status_code,422)
            rejected=client.post(detail+"/response",headers=headers,json={"decision":"reject"})
            self.assertEqual(rejected.status_code,200,rejected.text)
            self.assertFalse(rejected.json()["allocation_changed"])
            self.assertEqual(client.post(detail+"/response",headers=headers,json={"decision":"accept"}).status_code,409)
            no_work=client.put(f"/api/v1/members/{member}/participation",headers=headers,json={
                "work_date":str(day),"state":"not_join","source":"direct","evidence":"Synthetic participation response"})
            self.assertEqual(no_work.status_code,200,no_work.text)
            self.assertEqual(client.get("/api/v1/me/participation",headers=headers,
                params={"work_date":str(day)}).json()[0]["state"],"not_join")
            for period in ("history","obligations"):
                rows=client.get("/api/v1/me/work",headers=headers,params={"period":period})
                self.assertEqual(rows.status_code,200,rows.text)
                self.assertIn(allocation,[row["id"] for row in rows.json()])
            self.assertEqual(client.get(detail,headers=headers).json()["pay_rate"],before["pay_rate"])
        with self.owner() as db:
            self.assertEqual(db.execute("""SELECT count(*) FROM audit_events WHERE entity_id=%s
                AND action='member.work_response' AND actor_id=%s""",(allocation,user)).fetchone()[0],1)
            self.assertEqual(db.execute("SELECT status FROM work_allocations WHERE id=%s",(allocation,)).fetchone()[0],"planned")
            self.assertEqual(db.execute("""SELECT actor_id,new_values->>'source' FROM audit_events
                WHERE entity_id=%s AND action='member.work_response'""",(other,)).fetchone(),(leader,"assisted"))
