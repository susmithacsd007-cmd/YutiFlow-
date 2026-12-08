"""Read-only catalog, rolled-back probes and a committed synthetic reservation race.

Requires the exact disposable audit database. Never run against active YuktiFlow.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import psycopg
from psycopg import sql

DSN = "host=127.0.0.1 port=55489 dbname=yuktiflow_stage1_audit user=yukti_verify"
OUT = Path(__file__).resolve().parent


def connect():
    db = psycopg.connect(DSN)
    name, version, size = db.execute("""
        SELECT current_database(), current_setting('server_version_num')::int,
            (SELECT count(*) FROM shgs WHERE registration_no IN ('SYNTHETIC-DEMO-V1','SYNTHETIC-ISOLATION-V1'))
    """).fetchone()
    if name != "yuktiflow_stage1_audit" or version // 10000 != 16 or size != 2:
        db.close()
        raise RuntimeError("Expected the isolated PostgreSQL 16 synthetic audit database.")
    return db


def catalog():
    with connect() as db:
        tables = db.execute("""
          SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity
          FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname='public' AND c.relkind='r' AND c.relname<>'alembic_version' ORDER BY 1
        """).fetchall()
        assert len(tables)==58, tables
        head = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        server = db.execute("SHOW server_version").fetchone()[0]
        lines = ["# YuktiFlow PostgreSQL catalog appendix", "",
                 f"Observed PostgreSQL {server}, Alembic {head}, {len(tables)} business tables.",
                 "Source is the disposable migrated clone. Constraint definitions expose FK targets and defaults; where an FK omits an action, PostgreSQL uses NO ACTION.",
                 "A non-null FK requires a parent; an exact unique key on the child FK makes it one-to-one at most. Composite keys must be read together.",
                 "Row counts and business values are omitted.", ""]
        for table,rls,force in tables:
            cols=db.execute("""
                SELECT column_name,data_type,is_nullable,column_default,is_identity,is_generated
                FROM information_schema.columns WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position
            """,(table,)).fetchall()
            obj="public."+table
            constraints=db.execute("""
                SELECT conname,contype,pg_get_constraintdef(oid),convalidated FROM pg_constraint
                WHERE conrelid=%s::regclass ORDER BY contype,conname
            """,(obj,)).fetchall()
            indexes=db.execute("""
                SELECT indexname,indexdef FROM pg_indexes WHERE schemaname='public' AND tablename=%s ORDER BY indexname
            """,(table,)).fetchall()
            triggers=db.execute("""
                SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid=%s::regclass AND NOT tgisinternal ORDER BY tgname
            """,(obj,)).fetchall()
            lines += [f"## {table}","",f"RLS enabled: {rls}. Forced: {force}.",
                      "", "| Column | Type | Nullable | Default or generation |", "| --- | --- | --- | --- |"]
            lines.extend(f"| {col} | {typ} | {nullable} | `{default or ('IDENTITY' if identity=='YES' else generated if generated!='NEVER' else '—')}` |"
                         for col,typ,nullable,default,identity,generated in cols)
            for heading,rows in [
                ("Constraints", [f"`{label}` — `{rule}` (validated: {valid})" for label,_,rule,valid in constraints]),
                ("Indexes", [f"`{definition}`" for _,definition in indexes]),
                ("Triggers", [f"`{definition}`" for definition, in triggers]),
            ]:
                lines += ["", f"**{heading}**", ""]
                lines.extend(f"- {row}" for row in rows or ["None."])
            lines.append("")
        (OUT/"YuktiFlow-2.0-Catalog-Appendix.md").write_text("\n".join(lines),encoding="utf-8")
        return f"PostgreSQL {server}, revision {head}, {len(tables)} tables, RLS enabled on {sum(row[1] for row in tables)}"


def attempt(db, query, params=()):
    try:
        with db.transaction():
            return ("accepted", db.execute(query, params).fetchone() if "RETURNING" in query or query.lstrip().startswith("SELECT") else db.execute(query, params).rowcount)
    except psycopg.Error as error:
        return ("rejected", (error.sqlstate, error.diag.constraint_name, error.diag.message_primary))


def direct():
    results={}
    with connect() as db:
        try:
            tenant,actor=db.execute("SELECT shg_id,id FROM users WHERE email='coordinator@synthetic.invalid'").fetchone()
            oid,member,allocation,item,version=db.execute("""
                SELECT a.order_id,a.member_id,a.id,a.order_item_id,i.product_version_id FROM work_allocations a
                JOIN order_items i ON i.id=a.order_item_id WHERE a.shg_id=%s ORDER BY a.id LIMIT 1
            """,(tenant,)).fetchone()
            material,lot=db.execute("""
                SELECT material_id,id FROM material_lots WHERE shg_id=%s AND status='verified' LIMIT 1
            """,(tenant,)).fetchone()
            results["05 legacy member payment"] = attempt(db,"""
                INSERT INTO payments(shg_id,order_id,party,member_id,kind,amount,method,paid_at,recorded_by)
                VALUES (%s,%s,'member',%s,'advance',1,'cash',now(),%s) RETURNING id
            """,(tenant,oid,member,actor))
            results["08 original pay-rate edit"] = attempt(db,"""
                UPDATE work_allocations SET pay_rate=pay_rate+1 WHERE id=%s RETURNING pay_rate
            """,(allocation,))
            draft=db.execute("""
                INSERT INTO orders(shg_id,product_version_id,order_no,customer_name,quantity,offered_unit_price,due_at)
                VALUES (%s,%s,'AUDIT-DRAFT','Synthetic audit',1,100,now()+interval '2 days') RETURNING id
            """,(tenant,version)).fetchone()[0]
            db.execute("""
                INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price)
                VALUES (%s,%s,%s,1,100)
            """,(tenant,draft,version))
            results["03 multi-item confirmation"] = attempt(db,"""
                UPDATE orders SET status='confirmed',confirmed_at=now(),confirmed_by=%s WHERE id=%s RETURNING status
            """,(actor,draft))
            batch=db.execute("""
                INSERT INTO production_batches(shg_id,order_item_id,product_version_id,reference)
                VALUES (%s,%s,%s,'Audit evidence') RETURNING id
            """,(tenant,item,version)).fetchone()[0]
            statement="""
                INSERT INTO production_reports(shg_id,batch_id,order_item_id,product_version_id,allocation_id,
                    reported_by,quantity,idempotency_key,payload_hash)
                VALUES (%s,%s,%s,%s,%s,%s,1,%s,%s) RETURNING id
            """
            args=(tenant,batch,item,version,allocation,actor)
            db.execute(statement,(*args,"audit-report",bytes(32)))
            results["06 duplicate completion with same key"] = attempt(db,statement,(*args,"audit-report",bytes(32)))
            results["06 identical completion with fresh key"] = attempt(db,statement,(*args,"audit-report-new",bytes(32)))
            plan=db.execute("""
                INSERT INTO recovery_plans(order_id,source_order_version,input_fingerprint,created_by)
                SELECT id,current_version,'audit-initial-state',%s FROM orders WHERE id=%s RETURNING id
            """,(actor,oid)).fetchone()[0]
            candidate=db.execute("""
                INSERT INTO recovery_candidates(plan_id,label,scenario_inputs,feasibility)
                VALUES (%s,'Synthetic audit','{"schema_version":1}','feasible') RETURNING id
            """,(plan,)).fetchone()[0]
            db.execute("INSERT INTO workers DEFAULT VALUES")
            db.execute("""
                INSERT INTO material_lots(material_id,qty_expected,qty_received,unit_cost,status,available_at,received_at,verified_at,verified_by)
                VALUES (%s,1,1,1,'verified',now(),now(),now(),%s)
            """,(material,actor))
            results["09 approval after stock/worker changes"] = attempt(db,
                "SELECT public.approve_recovery_plan(%s,%s,%s,'audit-approval','audit-initial-state',true)",
                (plan,candidate,actor))
            role=sql.Identifier("yf_audit_"+uuid4().hex[:12])
            db.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(role))
            db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
            db.execute(sql.SQL("GRANT SELECT ON public.shgs TO {}").format(role))
            db.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
            results["10 read with missing tenant context"] = attempt(db,"SELECT count(DISTINCT id) FROM public.shgs")
            db.execute("RESET ROLE")
            event="""
                INSERT INTO business_events(shg_id,event_type,deduplication_key,payload)
                VALUES (%s,'synthetic.audit','audit-event','{}') RETURNING id
            """
            db.execute(event,(tenant,))
            results["12 duplicate event insert"] = attempt(db,event,(tenant,))
            results["12 repeated pending outbox reads"] = (
                db.execute("SELECT count(*) FROM business_event_outbox WHERE published_at IS NULL").fetchone()[0],
                db.execute("SELECT count(*) FROM business_event_outbox WHERE published_at IS NULL").fetchone()[0])
        finally:
            db.rollback()
    return results


def reservations():
    # A unique test material makes this race repeatable on the disposable clone.
    # The fixture and one winning reservation are committed to prove visibility.
    barrier = Barrier(2)
    with connect() as db:
        tenant, actor = db.execute(
            "SELECT shg_id,id FROM users WHERE email='coordinator@synthetic.invalid'"
        ).fetchone()
        orders = [row[0] for row in db.execute(
            "SELECT id FROM orders WHERE order_no IN ('DEMO-1','DEMO-2') ORDER BY id"
        )]
        material = db.execute("""
            INSERT INTO materials(shg_id,name,stock_unit) VALUES (%s,%s,'m') RETURNING id
        """, (tenant, f"SYNTHETIC Audit stock {uuid4().hex}")).fetchone()[0]
        db.execute("""
            INSERT INTO material_lots(material_id,qty_expected,qty_received,unit_cost,status,
                available_at,received_at,verified_at,verified_by)
            VALUES (%s,8,8,1,'verified',now(),now(),now(),%s)
        """,(material,actor))
    def reserve(oid):
        with connect() as db:
            db.execute("SET LOCAL statement_timeout='5s'")
            barrier.wait(timeout=5)
            return attempt(db,"SELECT reserve_material(%s,%s,5,now(),NULL,false,%s)",(oid,material,actor))[0]
    # Writes are isolated and committed only in the disposable audit clone.
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(reserve,orders))
    assert sorted(results)==["accepted","rejected"], results
    return results


if __name__ == "__main__":
    print(catalog())
    for scenario,result in direct().items():
        print(scenario, result)
    print("01 reservation race", reservations())
