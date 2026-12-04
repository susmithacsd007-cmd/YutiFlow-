import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from seed_sqlite_demo import seed
from sqlite_database import approve_deadline_recovery, configure_connection, immediate_write

ROOT = Path(__file__).resolve().parent
MIGRATION = ROOT / "sqlite_migrations" / "002_prototype.sql"


class PrototypeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.db"
        self.db = self.connect()
        self.addCleanup(self.db.close)
        with sqlite3.connect((ROOT / "yuktiflow-v1.backup.db").as_uri() + "?mode=ro", uri=True) as backup:
            backup.backup(self.db)
        self.db.executescript(MIGRATION.read_text(encoding="utf-8-sig"))
        seed(self.db)

    def connect(self):
        db = sqlite3.connect(self.path)
        configure_connection(db)
        return db

    def test_seed_and_variant_links(self):
        seed(self.db)
        self.assertEqual(self.db.execute("SELECT count(*) FROM members").fetchone(), (12,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM v_product_version_variant WHERE variant_id IS NOT NULL").fetchone(), (4,))
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE product_versions SET variant_id=3 WHERE id=1")

    def test_multi_item_draft_and_tenant_fk(self):
        self.assertEqual(self.db.execute("SELECT count(*) FROM order_items WHERE order_id=3").fetchone(), (2,))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "multi_item_confirmation_pending"):
            self.db.execute("UPDATE orders SET status='confirmed',confirmed_at=due_at WHERE id=3")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO order_items(shg_id,order_id,product_version_id,quantity,offered_unit_price) VALUES(2,3,2,1,10)")

    def test_capacity_with_separate_connections(self):
        barrier = threading.Barrier(2)

        def allocate(order_id, start, end):
            with closing(self.connect()) as db:
                barrier.wait(timeout=5)
                try:
                    with immediate_write(db):
                        db.execute("""INSERT INTO work_allocations(shg_id,order_id,member_id,task_id,availability_id,
                                   starts_at,ends_at,assigned_hours,pay_method,pay_rate)
                                   VALUES(1,?,1,1,1,?,?,1,'unit',12)""", (order_id, start, end))
                    return "accepted"
                except sqlite3.IntegrityError as error:
                    self.assertIn("allocation_capacity_or_context", str(error))
                    return "rejected"

        with ThreadPoolExecutor(max_workers=2) as executor:
            a = executor.submit(allocate, 1, "2026-12-05T12:00:00Z", "2026-12-05T13:00:00Z")
            b = executor.submit(allocate, 2, "2026-12-05T13:00:00Z", "2026-12-05T14:00:00Z")
            self.assertCountEqual([a.result(), b.result()], ["accepted", "rejected"])
        self.assertEqual(self.db.execute("SELECT sum(assigned_hours) FROM work_allocations").fetchone(), (4,))
        self.assertEqual(self.db.execute("SELECT phone,work_mode FROM members WHERE id=1").fetchone(), (None, "home"))

    def approve(self, **overrides):
        payload = dict(shg_id=1, actor_id=1, plan_id=1, candidate_id=1, expected_version=1, key="request-1", confirmed=True)
        payload.update(overrides)
        return approve_deadline_recovery(self.db, **payload)

    def test_recovery_replay_and_scope(self):
        with self.assertRaises(PermissionError):
            self.approve(shg_id=2)
        with self.assertRaisesRegex(ValueError, "confirmation_and_key_required"):
            self.approve(confirmed=False)
        first = self.approve()
        self.assertEqual(self.approve(), first)
        self.assertEqual(self.db.execute("SELECT current_version FROM orders WHERE id=1").fetchone(), (2,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM audit_events").fetchone(), (1,))
        with self.assertRaisesRegex(ValueError, "idempotency_payload_mismatch"):
            self.approve(candidate_id=2)

    def test_recovery_detects_shared_lot_change(self):
        with self.connect() as writer:
            writer.execute("UPDATE material_lots SET available_at='2026-12-12T12:00:00Z' WHERE id=2")
        writer.close()
        with self.assertRaisesRegex(ValueError, "stale_recovery"):
            self.approve()
        self.assertEqual(self.db.execute("SELECT count(*) FROM operation_requests").fetchone(), (0,))

    def test_failed_recovery_rolls_back_order(self):
        self.db.execute("""CREATE TRIGGER test_abort_audit BEFORE INSERT ON audit_events
                        BEGIN SELECT RAISE(ABORT,'test_failure'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "test_failure"):
            self.approve()
        self.assertEqual(self.db.execute("SELECT current_version FROM orders WHERE id=1").fetchone(), (1,))
        self.assertEqual(self.db.execute("SELECT is_approved FROM recovery_candidates WHERE id=1").fetchone(), (0,))

    def test_migration_preserves_existing_ids_and_rate(self):
        with sqlite3.connect(":memory:") as old:
            configure_connection(old)
            old.executescript((ROOT / "yuktiflow.sqlite.sql").read_text(encoding="utf-8-sig"))
            old.executescript("""
                INSERT INTO shgs(id,name) VALUES(40,'SYNTHETIC Existing');
                INSERT INTO products(id,shg_id,name) VALUES(41,40,'SYNTHETIC Existing product');
                INSERT INTO product_versions(id,product_id,shg_id,version_no,finished_unit,target_margin)
                VALUES(42,41,40,1,'jar',0.2);
                INSERT INTO product_tasks(id,product_version_id,name,seq,duration_basis,fixed_duration_hours,is_final,default_pay_rate)
                VALUES(43,42,'SYNTHETIC Pack',1,'fixed',1,1,25);
                UPDATE product_versions SET status='published',published_at='2026-12-04T08:00:00Z' WHERE id=42;
                INSERT INTO orders(id,shg_id,product_version_id,order_no,customer_name,quantity,offered_unit_price,due_at)
                VALUES(44,40,42,'SYNTHETIC-1','SYNTHETIC Customer',2,70,'2026-12-09T17:00:00Z');
            """)
            old.executescript(MIGRATION.read_text(encoding="utf-8-sig"))
            self.assertEqual(old.execute("SELECT order_id,product_version_id,quantity,offered_unit_price FROM order_items").fetchone(), (44,42,2,70))
            self.assertEqual(old.execute("SELECT id,default_pay_rate FROM product_tasks").fetchone(), (43,25))


if __name__ == "__main__":
    unittest.main()
