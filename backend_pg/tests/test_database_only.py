"""Direct database-only tests. The owner connection is for fixture preparation."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import os
from unittest import TestCase, skipUnless

import psycopg
from sqlalchemy.engine import make_url


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST")=="1", "Requires disposable PostgreSQL")
class DatabaseOnly(TestCase):
    def connect(self):
        url=make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def test_all_business_tables_have_rls_and_private_tables_deny_runtime_access(self):
        with self.connect() as db:
            tables, scoped=db.execute("""SELECT count(*),count(*) FILTER(WHERE relrowsecurity)
                FROM pg_class WHERE relkind='r' AND relnamespace='public'::regnamespace
                                  AND relname<>'alembic_version'""").fetchone()
            self.assertGreaterEqual(tables,65)
            self.assertEqual(tables,scoped)
            tenants=[row[0] for row in db.execute("SELECT id FROM shgs ORDER BY id")]
            db.execute("SET ROLE yukti_runtime")
            for tenant in tenants:
                db.execute("SELECT set_config('yuktiflow.shg_id',%s,true)",(str(tenant),))
                self.assertEqual(db.execute("SELECT id FROM shgs").fetchall(),[(tenant,)])
                self.assertEqual(db.execute("UPDATE orders SET customer_name=customer_name WHERE shg_id<>%s",(tenant,)).rowcount,0)
                db.commit()
                self.assertFalse(db.execute("SELECT id FROM shgs").fetchall())
                db.commit()
            for statement in ("SELECT * FROM cash_entries","SELECT * FROM compensation_member_consents",
                              "SELECT * FROM finished_stock_lots","SELECT * FROM v_cash_available"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with db.transaction():
                        db.execute(statement)
            db.rollback()
            db.execute("RESET ROLE")

    def test_cash_opening_receipt_partial_expense_and_reversal(self):
        with self.connect() as db:
            try:
                db.execute("""
                  DO $$ DECLARE s bigint; actor bigint; o bigint; expense bigint; entry bigint;
                    BEGIN
                      SELECT shg_id,id INTO s,actor FROM users WHERE email='coordinator@synthetic.invalid';
                      SELECT id INTO o FROM orders WHERE shg_id=s ORDER BY id LIMIT 1;
                      ASSERT (SELECT available_cash IS NULL FROM v_cash_available WHERE shg_id=s);
                      INSERT INTO cash_entries(shg_id,kind,amount,verified_by,evidence_ref)
                        VALUES(s,'opening',10000,actor,'synthetic opening balance');
                      INSERT INTO cash_entries(shg_id,kind,amount,order_id,verified_by,evidence_ref)
                        VALUES(s,'customer_advance',100,o,actor,'synthetic receipt');
                      INSERT INTO cash_commitments(shg_id,amount,recorded_by,evidence_ref)
                        VALUES(s,60,actor,'synthetic expense authorization') RETURNING id INTO expense;
                      INSERT INTO cash_entries(shg_id,kind,amount,commitment_id,verified_by,evidence_ref)
                        VALUES(s,'expense_payment',20,expense,actor,'synthetic expense partial') RETURNING id INTO entry;
                      ASSERT (SELECT recorded_cash FROM v_cash_available WHERE shg_id=s)=10080;
                      ASSERT (SELECT outstanding FROM v_expense_commitments WHERE id=expense)=40;
                      BEGIN
                        INSERT INTO cash_entries(shg_id,kind,amount,commitment_id,verified_by,evidence_ref)
                          VALUES(s,'expense_payment',41,expense,actor,'synthetic excess');
                        RAISE EXCEPTION 'Expense exceeded authorized amount';
                      EXCEPTION WHEN check_violation THEN NULL; END;
                      INSERT INTO cash_entries(shg_id,kind,amount,commitment_id,verified_by,evidence_ref,reverses_id)
                        VALUES(s,'expense_payment',20,expense,actor,'synthetic expense reversal',entry);
                      ASSERT (SELECT recorded_cash FROM v_cash_available WHERE shg_id=s)=10100;
                      ASSERT (SELECT outstanding FROM v_expense_commitments WHERE id=expense)=60;
                      BEGIN
                        INSERT INTO cash_commitments(shg_id,amount,recorded_by,evidence_ref)
                          VALUES(s,20000,actor,'synthetic unavailable expense');
                        RAISE EXCEPTION 'Expense commitment overbooked funds';
                      EXCEPTION WHEN check_violation THEN NULL; END;
                    END $$;
                """)
            finally:
                db.rollback()

    def test_late_competing_commitments_cannot_both_spend_cash(self):
        with self.connect() as db:
            tenant=db.execute("INSERT INTO shgs(name) VALUES('SYNTHETIC cash concurrency') RETURNING id").fetchone()[0]
            actor=db.execute("""INSERT INTO users(shg_id,full_name,email,password_hash)
                VALUES(%s,'Synthetic cash member','cash-race-'||%s::text||'@test.invalid','fixture') RETURNING id""",
                (tenant,tenant)).fetchone()[0]
            db.execute("""INSERT INTO cash_entries(shg_id,kind,amount,verified_by,evidence_ref)
                VALUES(%s,'opening',100,%s,'Synthetic observed opening')""",(tenant,actor))
        barrier=Barrier(2)
        def commit(n):
            try:
                with self.connect() as db:
                    db.execute("SET LOCAL statement_timeout='5s'")
                    barrier.wait(timeout=5)
                    db.execute("""INSERT INTO cash_commitments(shg_id,amount,recorded_by,evidence_ref)
                          VALUES(%s,60,%s,%s)""",(tenant,actor,f"Synthetic concurrent commitment {n}"))
                return True
            except psycopg.errors.CheckViolation:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(list(pool.map(commit,(1,2))),[True,False])
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT available_cash FROM v_cash_available WHERE shg_id=%s",(tenant,)).fetchone()[0],40)

    def test_delivery_without_finished_stock_is_rejected_and_item_task_fk_exists(self):
        with self.connect() as db:
            shg,order,item,actor=db.execute("""SELECT o.shg_id,o.id,i.id,o.confirmed_by
                FROM orders o JOIN order_items i ON i.order_id=o.id WHERE o.status='confirmed' ORDER BY o.id LIMIT 1""").fetchone()
            with self.assertRaisesRegex(psycopg.errors.CheckViolation,"reserved finished stock"):
                with db.transaction():
                    db.execute("""INSERT INTO order_item_deliveries(shg_id,order_id,order_item_id,quantity,dispatched_at,dispatched_by)
                        VALUES(%s,%s,%s,1,now(),%s)""",(shg,order,item,actor))
            for constraint in ("fk20_allocation_item_version","fk20_allocation_task_version","fk20_delivery_finished_reservation"):
                self.assertEqual(db.execute("SELECT convalidated FROM pg_constraint WHERE conname=%s",(constraint,)).fetchone(),(True,))
            db.rollback()

    def test_finished_stock_only_from_final_acceptance_and_dispatch_uses_claim(self):
        with self.connect() as db:
            try:
                db.execute("""
                  DO $$ DECLARE scope bigint; actor bigint; order_id bigint; item bigint; version_id bigint; task bigint;
                    member bigint; location bigint; slot_id bigint; allocation bigint; batch bigint;
                    report bigint; receipt bigint; inspection bigint; lot bigint; claim bigint; shipment bigint; begins timestamptz;
                  BEGIN
                    SELECT o.shg_id,o.confirmed_by,o.id,i.id,i.product_version_id
                        INTO scope,actor,order_id,item,version_id
                      FROM orders o JOIN order_items i ON i.order_id=o.id WHERE o.status='confirmed' ORDER BY o.id LIMIT 1;
                    SELECT id INTO task FROM product_tasks WHERE product_version_id=version_id AND is_final;
                    INSERT INTO members(shg_id,name) VALUES(scope,'Synthetic finishing evidence') RETURNING id INTO member;
                    begins:=now()+interval '1 day';
                    INSERT INTO member_availability(member_id,start_at,end_at,hours,status,confirmed_by,confirmed_at)
                      VALUES(member,begins,begins+interval '2 hours',2,'confirmed',actor,now()) RETURNING id INTO slot_id;
                    INSERT INTO work_allocations(shg_id,order_id,order_item_id,member_id,task_id,availability_id,
                         starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate)
                      VALUES(scope,order_id,item,member,task,slot_id,begins,begins+interval '1 hour',2,1,'unit',10)
                      RETURNING id INTO allocation;
                    INSERT INTO production_batches(shg_id,order_item_id,product_version_id,reference)
                       VALUES(scope,item,version_id,'Synthetic finished batch') RETURNING id INTO batch;
                    INSERT INTO production_reports(shg_id,batch_id,order_item_id,product_version_id,allocation_id,reported_by,
                           quantity,idempotency_key,payload_hash,business_event_key)
                       VALUES(scope,batch,item,version_id,allocation,actor,2,'synthetic finished report',decode(repeat('00',32),'hex'),
                              'synthetic finished evidence') RETURNING id INTO report;
                    INSERT INTO production_collections(shg_id,report_id,batch_id,quantity,collected_by)
                       VALUES(scope,report,batch,2,actor) RETURNING id INTO receipt;
                    INSERT INTO production_inspections(shg_id,collection_id,batch_id,accepted,rejected,rework,inspected_by)
                       VALUES(scope,receipt,batch,2,0,0,actor) RETURNING id INTO inspection;
                    INSERT INTO stock_locations(shg_id,name,kind) VALUES(scope,'Synthetic finished stock','facility') RETURNING id INTO location;
                    BEGIN
                      INSERT INTO finished_stock_lots(shg_id,product_version_id,inspection_id,location_id,quantity)
                        VALUES(scope,version_id,inspection,location,3);
                      RAISE EXCEPTION 'More finished stock than accepted units';
                    EXCEPTION WHEN check_violation THEN NULL; END;
                    INSERT INTO finished_stock_lots(shg_id,product_version_id,inspection_id,location_id,quantity)
                       VALUES(scope,version_id,inspection,location,2) RETURNING id INTO lot;
                    INSERT INTO finished_stock_reservations(shg_id,order_item_id,product_version_id,lot_id,quantity)
                       VALUES(scope,item,version_id,lot,2) RETURNING id INTO claim;
                    INSERT INTO order_item_deliveries(shg_id,order_id,order_item_id,quantity,dispatched_at,dispatched_by,finished_reservation_id)
                       VALUES(scope,order_id,item,1,now(),actor,claim) RETURNING id INTO shipment;
                    BEGIN
                      UPDATE finished_stock_reservations SET released_quantity=2 WHERE id=claim;
                      RAISE EXCEPTION 'Dispatched stock was released';
                    EXCEPTION WHEN check_violation THEN NULL; END;
                    UPDATE finished_stock_reservations SET released_quantity=1 WHERE id=claim;
                    BEGIN
                      INSERT INTO order_item_deliveries(shg_id,order_id,order_item_id,quantity,dispatched_at,dispatched_by,finished_reservation_id)
                        VALUES(scope,order_id,item,1,now(),actor,claim);
                      RAISE EXCEPTION 'Unreserved finished stock was dispatched';
                    EXCEPTION WHEN check_violation THEN NULL; END;
                    UPDATE order_item_deliveries SET acknowledged_at=now() WHERE id=shipment;
                    PERFORM set_config('yuktiflow.shg_id',scope::text,true);
                    PERFORM set_config('yuktiflow.actor_id',actor::text,true);
                    PERFORM set_config('yuktiflow.test_location',location::text,true);
                  END $$;
                """)
                db.execute("SET LOCAL ROLE yukti_runtime")
                self.assertEqual(db.execute("""SELECT physical,free FROM yf25_finished_available(
                    current_setting('yuktiflow.test_location')::bigint,now())""").fetchall(),[(1,1)])
            finally:
                db.rollback()

    def test_compensation_consent_requires_the_linked_member_and_is_unique(self):
        with self.connect() as db:
            try:
                db.execute("""
                  DO $$ DECLARE scope bigint; allocation bigint; member bigint; actor bigint; worker_user bigint; proposal bigint; collective bigint;
                  BEGIN
                    SELECT a.shg_id,a.id,a.member_id,u.id INTO scope,allocation,member,actor
                      FROM work_allocations a JOIN users u ON a.shg_id=u.shg_id AND u.email='coordinator@synthetic.invalid'
                      ORDER BY a.id LIMIT 1;
                    INSERT INTO users(shg_id,full_name,email,password_hash,role)
                      VALUES(scope,'Synthetic linked member','linked-consent@synthetic.invalid','fixture','viewer') RETURNING id INTO worker_user;
                    UPDATE members SET user_id=worker_user WHERE id=member;
                    INSERT INTO allocation_compensation_proposals(shg_id,allocation_id,member_id,proposed_by,reason,proposed_method,proposed_rate)
                      VALUES(scope,allocation,member,actor,'Synthetic correction request','unit',30) RETURNING id INTO proposal;
                    BEGIN
                       INSERT INTO compensation_member_consents(proposal_id,shg_id,member_id,consented_by,evidence_ref)
                         VALUES(proposal,scope,member,actor,'Synthetic wrong actor');
                       RAISE EXCEPTION 'A coordinator consented without being the member';
                    EXCEPTION WHEN check_violation THEN NULL; END;
                    INSERT INTO compensation_member_consents(proposal_id,shg_id,member_id,consented_by,evidence_ref)
                      VALUES(proposal,scope,member,worker_user,'Synthetic verified evidence');
                    INSERT INTO financial_policies(shg_id,version,minimum_voters,minimum_yes_fraction,created_by)
                      VALUES(scope,901,1,1,actor);
                    INSERT INTO payout_proposals(shg_id,policy_version,proposed_by,compensation_proposal_id)
                      VALUES(scope,901,actor,proposal) RETURNING id INTO collective;
                    BEGIN
                      INSERT INTO compensation_adjustment_authorizations
                        (proposal_id,shg_id,member_id,authorized_by,approval_reference,collective_proposal_id)
                        VALUES(proposal,scope,member,actor,'Synthetic authorization',collective);
                      RAISE EXCEPTION 'Unapproved collective decision accepted';
                    EXCEPTION WHEN check_violation THEN NULL; END;
                    INSERT INTO payout_items(shg_id,proposal_id,member_id,kind,amount)
                      VALUES(scope,collective,member,'advance',10);
                    INSERT INTO payout_eligible_members VALUES(collective,scope,member);
                    INSERT INTO payout_votes(proposal_id,shg_id,member_id,approves,recorded_by,source)
                      VALUES(collective,scope,member,true,actor,'verbal');
                    UPDATE payout_proposals SET approved_at=now(),resolution_reference='Synthetic authorization'
                      WHERE id=collective;
                    INSERT INTO compensation_adjustment_authorizations
                      (proposal_id,shg_id,member_id,authorized_by,approval_reference,collective_proposal_id)
                      VALUES(proposal,scope,member,actor,'Synthetic authorization',collective);
                    BEGIN
                      INSERT INTO compensation_adjustment_authorizations
                        (proposal_id,shg_id,member_id,authorized_by,approval_reference,collective_proposal_id)
                        VALUES(proposal,scope,member,actor,'Synthetic authorization',collective);
                      RAISE EXCEPTION 'Duplicate authorization accepted';
                    EXCEPTION WHEN unique_violation THEN NULL; END;
                    BEGIN
                       INSERT INTO compensation_member_consents(proposal_id,shg_id,member_id,consented_by,evidence_ref)
                         VALUES(proposal,scope,member,worker_user,'Synthetic duplicate');
                       RAISE EXCEPTION 'Duplicate consent accepted';
                    EXCEPTION WHEN unique_violation THEN NULL; END;
                  END $$;
                """)
            finally:
                db.rollback()

    def test_cross_source_financial_evidence_race(self):
        with self.connect() as db:
            shg, actor, order = db.execute("""
                SELECT u.shg_id,u.id,o.id FROM users u JOIN orders o ON o.shg_id=u.shg_id
                WHERE u.email='coordinator@synthetic.invalid' ORDER BY o.id LIMIT 1
            """).fetchone()
            db.execute("""INSERT INTO cash_entries(shg_id,kind,amount,verified_by,evidence_ref)
                VALUES (%s,'opening',100,%s,'synthetic targeted opening')
                ON CONFLICT DO NOTHING""", (shg, actor))
            token = db.execute("SELECT txid_current()::text").fetchone()[0]
        barrier = Barrier(2)

        def write(source):
            try:
                with self.connect() as db:
                    db.execute("SET LOCAL statement_timeout='5s'")
                    barrier.wait(timeout=5)
                    if source == "cash":
                        db.execute("""INSERT INTO cash_entries(shg_id,kind,amount,order_id,verified_by,evidence_ref)
                            VALUES (%s,'customer_receipt',15,%s,%s,%s)""",
                            (shg, order, actor, f" Synthetic Race {token} "))
                    else:
                        db.execute("""INSERT INTO payments(shg_id,order_id,party,kind,amount,method,reference,paid_at,recorded_by)
                            VALUES (%s,%s,'customer','payment',15,'cash',%s,now(),%s)""",
                            (shg, order, f"synthetic race {token}", actor))
                return "posted"
            except psycopg.errors.UniqueViolation:
                return "duplicate"

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(list(pool.map(write, ("cash", "legacy"))), ["posted", "duplicate"])
        with self.connect() as db:
            self.assertEqual(db.execute("""SELECT count(*) FROM financial_evidence_keys
                WHERE shg_id=%s AND evidence_key=%s""", (shg, f"synthetic race {token}")).fetchone()[0], 1)

    def test_recovery_evidence_rejects_stale_and_duplicate_candidates(self):
        with self.connect() as db:
            try:
                db.execute("""
                    DO $$ DECLARE o record; actor bigint; plan bigint; candidate bigint; fingerprint text; consent bigint; event bigint;
                    BEGIN
                      SELECT * INTO o FROM orders ORDER BY id LIMIT 1;
                      SELECT id INTO actor FROM users WHERE shg_id=o.shg_id ORDER BY id LIMIT 1;
                      fingerprint := yf20_recovery_fingerprint(o.shg_id,o.id);
                      INSERT INTO recovery_plans(order_id,source_order_version,input_fingerprint,created_by)
                        VALUES(o.id,o.current_version,fingerprint,actor) RETURNING id INTO plan;
                      INSERT INTO recovery_candidates(plan_id,label,scenario_inputs,feasibility)
                        VALUES(plan,'Synthetic candidate','{"schema_version":1}','feasible') RETURNING id INTO candidate;
                      BEGIN
                        INSERT INTO recovery_execution_evidence(plan_id,candidate_id,shg_id,approved_by,
                            idempotency_key,verified_fingerprint,confirmation_reference)
                          VALUES(plan,candidate,o.shg_id,actor,'stale','wrong','synthetic consent');
                        RAISE EXCEPTION 'Unverified fingerprint accepted';
                      EXCEPTION WHEN check_violation THEN NULL; END;
                      INSERT INTO recovery_candidate_consents(candidate_id,plan_id,shg_id,actor_id,confirmation_key,evidence_ref)
                        VALUES(candidate,plan,o.shg_id,actor,'synthetic approval','synthetic consent') RETURNING id INTO consent;
                      BEGIN
                        UPDATE recovery_candidates SET label='Changed after consent' WHERE id=candidate;
                        RAISE EXCEPTION 'Candidate changed after consent';
                      EXCEPTION WHEN check_violation THEN NULL; END;
                      INSERT INTO business_events(shg_id,order_id,actor_id,event_type,deduplication_key,payload)
                        VALUES(o.shg_id,o.id,actor,'recovery.executed','synthetic execution',
                          jsonb_build_object('plan_id',plan,'candidate_id',candidate,'fingerprint',fingerprint)) RETURNING id INTO event;
                      INSERT INTO recovery_execution_evidence(plan_id,candidate_id,shg_id,approved_by,
                          idempotency_key,verified_fingerprint,confirmation_reference,consent_id,execution_event_id)
                        VALUES(plan,candidate,o.shg_id,actor,'verified',fingerprint,'synthetic consent',consent,event);
                      BEGIN
                        INSERT INTO recovery_execution_evidence SELECT * FROM recovery_execution_evidence WHERE plan_id=plan;
                        RAISE EXCEPTION 'Duplicate execution evidence accepted';
                      EXCEPTION WHEN unique_violation THEN NULL; END;
                      ASSERT (SELECT status FROM recovery_plans WHERE id=plan)='open';
                    END $$;
                """)
            finally:
                db.rollback()

    def test_order_commitment_evidence_binds_item_quote_and_allocation(self):
        with self.connect() as db:
            try:
                db.execute("""
                    DO $$ DECLARE a record; current_revision integer; actor bigint;
                    BEGIN
                      SELECT w.id,w.shg_id,w.order_id,w.order_item_id,o.current_version INTO a
                        FROM work_allocations w JOIN orders o ON o.id=w.order_id ORDER BY w.id LIMIT 1;
                      SELECT id INTO actor FROM users WHERE shg_id=a.shg_id ORDER BY id LIMIT 1;
                      SELECT coalesce(max(revision),0)+1 INTO current_revision FROM order_quote_revisions WHERE order_id=a.order_id;
                      INSERT INTO order_quote_revisions(shg_id,order_id,revision,order_version,snapshot,created_by)
                        VALUES(a.shg_id,a.order_id,current_revision,a.current_version,'{}',actor);
                      BEGIN
                        INSERT INTO order_commitment_proofs(shg_id,order_id,order_item_id,quote_revision,order_version,allocation_id)
                          VALUES(a.shg_id,a.order_id,a.order_item_id,current_revision,a.current_version+1,a.id);
                        RAISE EXCEPTION 'Proof accepted a different quote version';
                      EXCEPTION WHEN foreign_key_violation THEN NULL; END;
                      INSERT INTO order_commitment_proofs(shg_id,order_id,order_item_id,quote_revision,order_version,allocation_id)
                        VALUES(a.shg_id,a.order_id,a.order_item_id,current_revision,a.current_version,a.id);
                    END $$;
                """)
            finally:
                db.rollback()
