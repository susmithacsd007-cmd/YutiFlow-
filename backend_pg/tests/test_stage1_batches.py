"""Database invariants for the staged YuktiFlow 2.0 migrations."""

from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier
from unittest import TestCase, skipUnless

import psycopg
from sqlalchemy.engine import make_url


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST") == "1", "Requires a disposable seeded database")
class StageOneBatches(TestCase):
    def connect(self):
        url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def run_test(self, sql):
        with self.connect() as db:
            try:
                db.execute(sql)
            finally:
                db.rollback()

    def test_parent_backfill_and_actor_scope(self):
        self.run_test("""
            DO $$ DECLARE tenant bigint; outsider bigint; allocation bigint;
            BEGIN
              SELECT shg_id,id INTO tenant,allocation FROM work_allocations ORDER BY id LIMIT 1;
              SELECT id INTO outsider FROM users WHERE shg_id<>tenant LIMIT 1;
              ASSERT allocation IS NOT NULL AND outsider IS NOT NULL;
              ASSERT EXISTS(SELECT 1 FROM production_events WHERE allocation_id=allocation AND shg_id=tenant);
              BEGIN
                INSERT INTO production_events(allocation_id,reported_qty,accepted_qty,rejected_qty,rework_qty,recorded_by)
                    VALUES (allocation,1,1,0,0,outsider);
                RAISE EXCEPTION 'Cross-SHG production recorder accepted';
              EXCEPTION WHEN foreign_key_violation THEN NULL;
              END;
              ASSERT (SELECT count(*) FROM users u JOIN shg_role_assignments r
                ON (r.shg_id,r.user_id,r.role)=(u.shg_id,u.id,u.role)
                WHERE u.email IN ('coordinator@synthetic.invalid','isolation@synthetic.invalid'))=2;
            END $$;
        """)

    def test_simultaneous_cross_group_join_has_one_winner(self):
        with self.connect() as db:
            users = db.execute("""SELECT shg_id,id FROM users
                WHERE email IN ('coordinator@synthetic.invalid','isolation@synthetic.invalid')
                ORDER BY shg_id""").fetchall()
            self.assertEqual(len({tenant for tenant, _ in users}), 2)
            worker = db.execute("INSERT INTO workers DEFAULT VALUES RETURNING id").fetchone()[0]
            memberships = []
            for tenant, actor in users:
                member = db.execute("""INSERT INTO members(shg_id,name,work_mode)
                    VALUES (%s,'Synthetic concurrent worker','home') RETURNING id""", (tenant,)).fetchone()[0]
                db.execute("""INSERT INTO worker_memberships(worker_id,shg_id,member_id,verified_by)
                    VALUES (%s,%s,%s,%s)""", (worker,tenant,member,actor))
                memberships.append((worker,tenant,member,actor))
        barrier = Barrier(2)

        def join(values):
            try:
                with self.connect() as db:
                    db.execute("SET LOCAL statement_timeout='5s'")
                    barrier.wait(timeout=5)
                    db.execute("""INSERT INTO worker_daily_participation
                        (worker_id,shg_id,member_id,recorded_by,work_date,state,confirmed_minutes)
                        VALUES (%s,%s,%s,%s,current_date,'join',120)""", values)
                return "joined"
            except psycopg.errors.UniqueViolation:
                return "busy"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(join, memberships)), ["joined", "busy"])

    def test_collection_and_reinspection_cannot_double_count(self):
        self.run_test("""
            DO $$ DECLARE tenant bigint; actor bigint; alloc bigint; item bigint; version_id bigint;
                batch bigint; report bigint; collection bigint; inspection bigint;
            BEGIN
              SELECT w.shg_id,w.id,w.order_item_id,oi.product_version_id INTO tenant,alloc,item,version_id
                FROM work_allocations w JOIN order_items oi ON oi.id=w.order_item_id ORDER BY w.id LIMIT 1;
              SELECT id INTO actor FROM users WHERE shg_id=tenant LIMIT 1;
              INSERT INTO work_allocations(shg_id,order_id,order_item_id,member_id,task_id,availability_id,
                  starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate)
                SELECT w.shg_id,w.order_id,w.order_item_id,w.member_id,w.task_id,w.availability_id,
                  free.starts_at,free.starts_at+interval '1 hour',5,1,w.pay_method,w.pay_rate
                FROM work_allocations w CROSS JOIN LATERAL (
                  SELECT max(ends_at) AS starts_at FROM work_allocations WHERE availability_id=w.availability_id
                ) free WHERE w.id=alloc
                RETURNING id INTO alloc;
              INSERT INTO production_batches(shg_id,order_item_id,product_version_id,reference)
                VALUES(tenant,item,version_id,'Synthetic batch') RETURNING id INTO batch;
              INSERT INTO production_reports(shg_id,batch_id,order_item_id,product_version_id,allocation_id,reported_by,quantity,idempotency_key,payload_hash,business_event_key)
                VALUES(tenant,batch,item,version_id,alloc,actor,5,'stage1-report',decode(repeat('00',32),'hex'),'stage1-event') RETURNING id INTO report;
              ASSERT NOT EXISTS(SELECT 1 FROM production_collections WHERE report_id=report);
              INSERT INTO production_collections(shg_id,report_id,batch_id,quantity,collected_by)
                VALUES(tenant,report,batch,4,actor) RETURNING id INTO collection;
              BEGIN
                INSERT INTO production_collections(shg_id,report_id,batch_id,quantity,collected_by) VALUES(tenant,report,batch,2,actor);
                RAISE EXCEPTION 'Overcollection accepted';
              EXCEPTION WHEN check_violation THEN NULL; END;
              INSERT INTO production_inspections(shg_id,collection_id,batch_id,accepted,rejected,rework,inspected_by)
                VALUES(tenant,collection,batch,2,0,2,actor) RETURNING id INTO inspection;
              INSERT INTO production_inspections(shg_id,collection_id,batch_id,reinspection_of_id,accepted,rejected,rework,inspected_by)
                VALUES(tenant,collection,batch,inspection,2,0,0,actor);
              BEGIN
                INSERT INTO production_inspections(shg_id,collection_id,batch_id,reinspection_of_id,accepted,rejected,rework,inspected_by)
                  VALUES(tenant,collection,batch,inspection,1,0,0,actor);
                RAISE EXCEPTION 'Rework double counted';
              EXCEPTION WHEN check_violation THEN NULL; END;
            END $$;
        """)

    def test_payout_requires_votes_limits_partial_payments_and_audits_reversals(self):
        self.run_test("""
            DO $$ DECLARE tenant bigint; actor bigint; member bigint; proposal bigint; item bigint; payment bigint;
            BEGIN
              INSERT INTO shgs(name) VALUES('Synthetic advance guard fixture') RETURNING id INTO tenant;
              INSERT INTO users(shg_id,email,full_name,password_hash)
                VALUES(tenant,'advance-guard@synthetic.invalid','Synthetic coordinator','disabled-fixture') RETURNING id INTO actor;
              INSERT INTO members(shg_id,name,work_mode)
                VALUES(tenant,'Synthetic advance recipient','home') RETURNING id INTO member;
              INSERT INTO cash_entries(shg_id,kind,amount,verified_by,evidence_ref)
                VALUES(tenant,'opening',100,actor,'Synthetic advance cash opening');
              INSERT INTO financial_policies(shg_id,version,minimum_voters,minimum_yes_fraction,created_by) VALUES(tenant,900,1,1,actor);
              INSERT INTO payout_proposals(shg_id,policy_version,proposed_by) VALUES(tenant,900,actor) RETURNING id INTO proposal;
              INSERT INTO payout_items(shg_id,proposal_id,member_id,kind,amount) VALUES(tenant,proposal,member,'advance',100) RETURNING id INTO item;
              BEGIN
                INSERT INTO payout_transactions(shg_id,payout_item_id,amount,method,recorded_by,occurred_at,idempotency_key,payload_hash)
                    VALUES(tenant,item,60,'cash',actor,now(),'stage1-preapproval',decode(repeat('00',32),'hex'));
                RAISE EXCEPTION 'Payout before approval accepted';
              EXCEPTION WHEN check_violation THEN NULL; END;
              INSERT INTO payout_eligible_members VALUES(proposal,tenant,member);
              INSERT INTO payout_votes(proposal_id,shg_id,member_id,approves,recorded_by,source)
                VALUES(proposal,tenant,member,true,actor,'synthetic meeting');
              UPDATE payout_proposals SET approved_at=now(),resolution_reference='Synthetic resolution' WHERE id=proposal;
              INSERT INTO payout_transactions(shg_id,payout_item_id,amount,method,recorded_by,occurred_at,idempotency_key,payload_hash)
                VALUES(tenant,item,60,'cash',actor,now(),'stage1-partial',decode(repeat('00',32),'hex')) RETURNING id INTO payment;
              BEGIN
                INSERT INTO payout_transactions(shg_id,payout_item_id,amount,method,recorded_by,occurred_at,idempotency_key,payload_hash)
                  VALUES(tenant,item,41,'cash',actor,now(),'stage1-overpayment',decode(repeat('00',32),'hex'));
                RAISE EXCEPTION 'Overpayment accepted';
              EXCEPTION WHEN check_violation THEN NULL; END;
              INSERT INTO payout_transactions(shg_id,payout_item_id,amount,method,recorded_by,occurred_at,idempotency_key,payload_hash,reverses_id)
                VALUES(tenant,item,60,'cash',actor,now(),'stage1-reversal',decode(repeat('00',32),'hex'),payment);
              INSERT INTO payout_transactions(shg_id,payout_item_id,amount,method,recorded_by,occurred_at,idempotency_key,payload_hash)
                VALUES(tenant,item,100,'cash',actor,now(),'stage1-replacement',decode(repeat('00',32),'hex'));
            END $$;
        """)

    def test_event_and_outbox_are_written_and_rolled_back_together(self):
        self.run_test("""
            DO $$ DECLARE tenant bigint; event bigint;
            BEGIN
              SELECT id INTO tenant FROM shgs ORDER BY id LIMIT 1;
              BEGIN
                INSERT INTO business_events(shg_id,event_type,deduplication_key,payload)
                  VALUES(tenant,'synthetic.test','stage1-outbox','{}') RETURNING id INTO event;
                ASSERT EXISTS(SELECT 1 FROM business_event_outbox WHERE event_id=event AND shg_id=tenant);
                RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='Force rollback';
              EXCEPTION WHEN serialization_failure THEN NULL; END;
              ASSERT NOT EXISTS(SELECT 1 FROM business_events WHERE id=event);
              ASSERT NOT EXISTS(SELECT 1 FROM business_event_outbox WHERE event_id=event);
            END $$;
        """)

    def test_lot_commitments_reject_expected_expired_and_overdrawn_stock(self):
        self.run_test("""
            DO $$ DECLARE r material_reservations%ROWTYPE; verified bigint; expected bigint;
            BEGIN
              SELECT * INTO r FROM material_reservations WHERE status='active' ORDER BY id LIMIT 1;
              SELECT id INTO verified FROM material_lots WHERE material_id=r.material_id AND status='verified' LIMIT 1;
              SELECT id INTO expected FROM material_lots WHERE material_id=r.material_id AND status='expected' LIMIT 1;
              ASSERT verified IS NOT NULL AND expected IS NOT NULL;
              BEGIN
                INSERT INTO material_lot_commitments(shg_id,reservation_id,material_id,lot_id,quantity)
                  VALUES(r.shg_id,r.id,r.material_id,expected,1);
                RAISE EXCEPTION 'Expected inventory accepted';
              EXCEPTION WHEN check_violation THEN NULL; END;
              BEGIN
                UPDATE material_lots SET expires_at=now()-interval '1 day' WHERE id=verified;
                INSERT INTO material_lot_commitments(shg_id,reservation_id,material_id,lot_id,quantity)
                  VALUES(r.shg_id,r.id,r.material_id,verified,1);
                RAISE EXCEPTION 'Expired inventory accepted';
              EXCEPTION WHEN check_violation THEN NULL; END;
              BEGIN
                INSERT INTO material_lot_commitments(shg_id,reservation_id,material_id,lot_id,quantity)
                  VALUES(r.shg_id,r.id,r.material_id,verified,r.qty_reserved+1);
                RAISE EXCEPTION 'Reserved quantity exceeded';
              EXCEPTION WHEN check_violation THEN NULL; END;
              INSERT INTO material_lot_commitments(shg_id,reservation_id,material_id,lot_id,quantity)
                VALUES(r.shg_id,r.id,r.material_id,verified,1);
            END $$;
        """)

    def test_settings_revision_and_verified_partial_receipt(self):
        self.run_test("""
            DO $$ DECLARE tenant bigint; actor bigint; material bigint; supplier bigint; purchase bigint;
                line_id bigint; lot_id bigint; original_revision integer; amount numeric;
            BEGIN
              SELECT u.shg_id,u.id,s.settings_revision INTO tenant,actor,original_revision
                FROM users u JOIN shgs s ON s.id=u.shg_id WHERE u.email='coordinator@synthetic.invalid';
              UPDATE shgs SET preferred_language='te' WHERE id=tenant;
              ASSERT EXISTS(SELECT 1 FROM shg_settings_revisions
                WHERE shg_id=tenant AND revision=original_revision+1 AND snapshot->>'preferred_language'='te');
              UPDATE shgs SET preferred_language='te' WHERE id=tenant;
              ASSERT (SELECT settings_revision FROM shgs WHERE id=tenant)=original_revision+1;
              SELECT id INTO material FROM materials WHERE shg_id=tenant ORDER BY id LIMIT 1;
              INSERT INTO stakeholders(shg_id,kind,name) VALUES (tenant,'supplier','Synthetic supplier') RETURNING id INTO supplier;
              INSERT INTO procurement_orders(shg_id,supplier_id,reference)
                VALUES (tenant,supplier,'Synthetic PO') RETURNING id INTO purchase;
              INSERT INTO procurement_lines(shg_id,purchase_id,material_id,quantity,unit_price)
                VALUES (tenant,purchase,material,40,50) RETURNING id INTO line_id;
              SELECT id INTO lot_id FROM material_lots WHERE material_id=material AND status='verified' LIMIT 1;
              INSERT INTO procurement_receipts(shg_id,purchase_line_id,material_id,lot_id,verified_by)
                VALUES (tenant,line_id,material,lot_id,actor) RETURNING received_quantity INTO amount;
              ASSERT amount=30;
              SELECT id INTO lot_id FROM material_lots WHERE material_id=material AND status='expected' LIMIT 1;
              BEGIN
                INSERT INTO procurement_receipts(shg_id,purchase_line_id,material_id,lot_id,verified_by)
                  VALUES (tenant,line_id,material,lot_id,actor);
                RAISE EXCEPTION 'Expected material accepted as verified receipt';
              EXCEPTION WHEN check_violation THEN NULL; END;
              INSERT INTO material_lots(material_id,qty_expected,qty_received,unit_cost,status,available_at,received_at,verified_at,verified_by)
                VALUES (material,11,11,50,'verified',now(),now(),now(),actor) RETURNING id INTO lot_id;
              BEGIN
                INSERT INTO procurement_receipts(shg_id,purchase_line_id,material_id,lot_id,verified_by)
                  VALUES (tenant,line_id,material,lot_id,actor);
                RAISE EXCEPTION 'Received above purchase quantity';
              EXCEPTION WHEN check_violation THEN NULL; END;
            END $$;
        """)

    def test_concurrent_payouts_cannot_exceed_approval(self):
        with self.connect() as db:
            tenant, actor = db.execute("""SELECT shg_id,id FROM users
                WHERE email='coordinator@synthetic.invalid'""").fetchone()
            member = db.execute("SELECT id FROM members WHERE shg_id=%s ORDER BY id LIMIT 1", (tenant,)).fetchone()[0]
            version = db.execute("SELECT coalesce(max(version),0)+1 FROM financial_policies WHERE shg_id=%s", (tenant,)).fetchone()[0]
            db.execute("""INSERT INTO financial_policies
                (shg_id,version,minimum_voters,minimum_yes_fraction,created_by) VALUES(%s,%s,1,1,%s)""", (tenant,version,actor))
            proposal = db.execute("""INSERT INTO payout_proposals
                (shg_id,policy_version,proposed_by) VALUES(%s,%s,%s) RETURNING id""", (tenant,version,actor)).fetchone()[0]
            item = db.execute("""INSERT INTO payout_items(shg_id,proposal_id,member_id,kind,amount)
                VALUES(%s,%s,%s,'advance',100) RETURNING id""", (tenant,proposal,member)).fetchone()[0]
            db.execute("INSERT INTO payout_eligible_members VALUES(%s,%s,%s)", (proposal,tenant,member))
            db.execute("""INSERT INTO payout_votes(proposal_id,shg_id,member_id,approves,recorded_by,source)
                VALUES(%s,%s,%s,true,%s,'synthetic test')""", (proposal,tenant,member,actor))
            db.execute("""UPDATE payout_proposals SET approved_at=now(),resolution_reference='Synthetic approval'
                WHERE id=%s""", (proposal,))
        barrier = Barrier(2)

        def pay(attempt):
            try:
                with self.connect() as db:
                    db.execute("SET LOCAL statement_timeout='5s'")
                    barrier.wait(timeout=5)
                    db.execute("""INSERT INTO payout_transactions
                      (shg_id,payout_item_id,amount,method,recorded_by,occurred_at,idempotency_key,payload_hash)
                      VALUES(%s,%s,60,'cash',%s,now(),%s,%s)""",
                               (tenant,item,actor,f'synthetic-race-{item}-{attempt}',bytes(32)))
                return "paid"
            except psycopg.errors.CheckViolation:
                return "blocked"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(pay, (1, 2))), ["paid", "blocked"])
