import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date,timedelta
from threading import Barrier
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
class WorkforcePostgreSQL(TestCase):
    def owner(self):
        url=make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def client(self):
        with patch.dict(os.environ,{"DATABASE_URL":os.environ["YUKTI_RUNTIME_TEST_URL"]}):
            return TestClient(create_app())

    def login(self,client,email,password="synthetic-workforce-pass"):
        response=client.post("/api/v1/auth/login",json={"email":email,"password":password})
        self.assertEqual(response.status_code,200,response.text)
        return {"Authorization":"Bearer "+response.json()["token"]}

    def group(self,db):
        key=uuid4().hex[:10]
        shg=db.execute("INSERT INTO shgs(name) VALUES(%s) RETURNING id",(f"Synthetic workforce {key}",)).fetchone()[0]
        email=f"worker-admin-{key}@synthetic.invalid"
        coordinator=db.execute("""INSERT INTO users(shg_id,full_name,email,password_hash)
                       VALUES(%s,'Synthetic coordinator',%s,%s) RETURNING id""",
                       (shg,email,password_hash("synthetic-workforce-pass"))).fetchone()[0]
        return shg,email,coordinator

    def create(self,client,headers):
        response=client.post("/api/v1/members",headers=headers,json={
            "name":"Synthetic no-phone member","work_mode":"home",
            "preferred_language":"te","accessibility_notes":"Coordinator-assisted access"})
        self.assertEqual(response.status_code,201,response.text)
        self.assertIsNone(response.json()["phone"])
        return response.json()["id"]

    def set_link(self,db,worker,shg,member,verifier):
        db.execute("""INSERT INTO worker_memberships(worker_id,shg_id,member_id,verified_by)
                       VALUES(%s,%s,%s,%s)""",(worker,shg,member,verifier))

    def test_profiles_skills_capacity_and_direct_evidence(self):
        with self.owner() as db:
            shg,email,actor=self.group(db)
            _,other,_=self.group(db)
        with self.client() as client:
            headers=self.login(client,email)
            foreign=self.login(client,other)
            member=self.create(client,headers)
            path=f"/api/v1/members/{member}"
            self.assertEqual(client.get(path,headers=foreign).status_code,404)
            update=client.put(path,headers=headers,json={"work_mode":"hybrid"})
            self.assertEqual(update.status_code,200,update.text)
            self.assertEqual(update.json()["work_mode"],"hybrid")
            skill=client.post(path+"/skills",headers=headers,json={"name":"Hand printing","proficiency":"skilled"})
            self.assertEqual(skill.status_code,201,skill.text)
            self.assertEqual(client.get(path,headers=headers).json()["skills"][0]["skill_name"],"Hand printing")
            work_date=(date.today()+timedelta(days=2)).isoformat()
            pending=client.get("/api/v1/workforce/capacity",headers=headers,params={
                "work_date":work_date,"skill":"Hand printing","minutes_per_unit":"60"})
            self.assertEqual(pending.json()["status"],"INSUFFICIENT_DATA")
            body={"work_date":work_date,"state":"join","source":"assisted","evidence":"Member reported to coordinator"}
            self.assertEqual(client.put(path+"/participation",headers=headers,json=body).status_code,422)
            body["confirmed_minutes"]=120
            self.assertEqual(client.put(path+"/participation",headers=headers,json=body).status_code,404)
            with self.owner() as db:
                worker=db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
                self.set_link(db,worker,shg,member,actor)
                direct_email=f"worker-{uuid4().hex}@synthetic.invalid"
                direct_id=db.execute("""INSERT INTO users(shg_id,full_name,email,password_hash,role)
                    VALUES(%s,'Synthetic worker',%s,%s,'viewer') RETURNING id""",
                    (shg,direct_email,password_hash("synthetic-workforce-pass"))).fetchone()[0]
                db.execute("UPDATE members SET user_id=%s WHERE id=%s",(direct_id,member))
            joined=client.put(path+"/participation",headers=headers,json=body)
            self.assertEqual(joined.json()["status"],"join",joined.text)
            result=client.get("/api/v1/workforce/capacity",headers=headers,params={
                "work_date":work_date,"skill":"Hand printing","minutes_per_unit":"60"})
            self.assertEqual(result.json()["confirmed_upper_bound_units"],2)
            direct=self.login(client,direct_email)
            self.assertEqual(client.get(path,headers=direct).status_code,403)
            self.assertEqual(client.put(path+"/participation",headers=direct,json=body).status_code,403)
            self.assertEqual(client.put(path+"/participation",headers=direct,json={
                **body,"source":"direct","state":"not_join","confirmed_minutes":None}).json()["status"],"not_join")
            self.assertEqual(client.put(path+"/status",headers=headers,json={"active":False}).status_code,200)
            self.assertIsNotNone(client.get(path,headers=headers).json()["archived_at"])
            self.assertEqual(client.put(path+"/status",headers=headers,json={"active":True}).status_code,200)
        with self.owner() as db:
            rows=db.execute("""SELECT new_values->>'source',actor_id FROM audit_events
                WHERE entity_id=%s AND action='member.participation' ORDER BY id""",(member,)).fetchall()
            self.assertEqual(rows,[("assisted",actor),("direct",direct_id)])
            self.assertTrue(db.execute("SELECT 1 FROM worker_memberships WHERE member_id=%s",(member,)).fetchone())

    def test_same_worker_join_has_one_winner_and_busy_is_private(self):
        with self.owner() as db:
            groups=[self.group(db),self.group(db)]
        with self.client() as client:
            credentials=[self.login(client,email) for _,email,_ in groups]
            members=[self.create(client,headers) for headers in credentials]
            with self.owner() as db:
                worker=db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
                for (shg,_,actor),member in zip(groups,members):
                    self.set_link(db,worker,shg,member,actor)
            day=(date.today()+timedelta(days=2)).isoformat()
            barrier=Barrier(2)

            def join(i):
                barrier.wait(timeout=5)
                return client.put(f"/api/v1/members/{members[i]}/participation",headers=credentials[i],json={
                    "work_date":day,"state":"join","confirmed_minutes":90,"source":"assisted","evidence":"Synthetic confirmation"})

            with ThreadPoolExecutor(max_workers=2) as pool:
                responses=list(pool.map(join,range(2)))
            self.assertCountEqual([response.status_code for response in responses],[200,409])
            blocked=next(i for i,response in enumerate(responses) if response.status_code==409)
            busy=client.get(f"/api/v1/members/{members[blocked]}/busy",headers=credentials[blocked],
                            params={"work_date":day})
            self.assertEqual(busy.json(),{"busy":True})

    def test_not_join_retains_obligation_and_records_disruption(self):
        with self.client() as client:
            headers=self.login(client,"coordinator@synthetic.invalid","yukti-demo")
            member=self.create(client,headers)
            day=date.today()+timedelta(days=3)
            with self.owner() as db:
                shg,actor=db.execute("SELECT shg_id,id FROM users WHERE email='coordinator@synthetic.invalid'").fetchone()
                worker=db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
                self.set_link(db,worker,shg,member,actor)
                order,task=db.execute("""SELECT o.id,t.id FROM orders o JOIN product_tasks t
                    ON t.product_version_id=o.product_version_id WHERE o.shg_id=%s AND o.order_no='DEMO-1' LIMIT 1""",(shg,)).fetchone()
                slot,start=db.execute("""INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
                    VALUES(%s,%s::date+interval '4 hours',%s::date+interval '8 hours',4,'confirmed',%s,now())
                    RETURNING id,start_at""",(member,day,day,actor)).fetchone()
            endpoint=f"/api/v1/members/{member}/participation"
            body={"work_date":day.isoformat(),"state":"join","confirmed_minutes":120,"source":"assisted","evidence":"Member reported today"}
            self.assertEqual(client.put(endpoint,headers=headers,json=body).json()["status"],"join")
            with self.owner() as db:
                allocation=db.execute("""INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,availability_id,
                    starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate)
                    VALUES(%s,%s,%s,%s,%s,%s,%s+interval '1 hour',1,1,'unit',12) RETURNING id""",
                    (shg,order,member,task,slot,start,start)).fetchone()[0]
            declined=client.put(endpoint,headers=headers,json={**body,"state":"not_join","confirmed_minutes":None})
            self.assertEqual(declined.json()["status"],"obligations_retained",declined.text)
            self.assertEqual(client.put(f"/api/v1/members/{member}/status",headers=headers,json={"active":False}).status_code,409)
        with self.owner() as db:
            self.assertEqual(db.execute("SELECT status,pay_rate FROM work_allocations WHERE id=%s",(allocation,)).fetchone(),
                             ("planned",12))
            self.assertEqual(db.execute("""SELECT state,blocks_new_work FROM worker_daily_participation
                WHERE worker_id=%s AND work_date=%s""",(worker,day)).fetchone(),("join",True))
            self.assertTrue(db.execute("""SELECT id FROM disruption_events WHERE affected_member_id=%s
                AND order_id=%s AND type='member_unavailable'""",(member,order)).fetchone())
            with self.assertRaises(psycopg.errors.CheckViolation):
                with db.transaction():
                    db.execute("""INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,availability_id,
                        starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate)
                        VALUES(%s,%s,%s,%s,%s,%s+interval '1 hour',%s+interval '2 hours',1,1,'unit',12)""",
                        (shg,order,member,task,slot,start,start))
