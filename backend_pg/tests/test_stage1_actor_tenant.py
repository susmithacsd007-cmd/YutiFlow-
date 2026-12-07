"""Stage 1 tests. Run only against a migrated synthetic database."""

import os
from unittest import TestCase, skipUnless

import psycopg
from sqlalchemy.engine import make_url


@skipUnless(os.getenv("YUKTI_DISPOSABLE_TEST") == "1", "Requires an explicitly disposable database")
class ActorTenantIntegrity(TestCase):
    def connect(self):
        url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
        return psycopg.connect(url.render_as_string(hide_password=False))

    def test_migration_validates_all_eight_composite_foreign_keys(self):
        names = {
            "fk_audit_actor_tenant", "fk_lot_verifier_tenant", "fk_reservation_creator_tenant",
            "fk_order_confirmer_tenant", "fk_order_settler_tenant", "fk_payment_recorder_tenant",
            "fk_payment_voider_tenant", "fk_version_publisher_tenant",
        }
        with self.connect() as db:
            rows = db.execute("""
                SELECT conname, convalidated, pg_get_constraintdef(oid)
                FROM pg_constraint WHERE conname = ANY (%s) AND confrelid = 'public.users'::regclass
            """, (list(names),)).fetchall()
        self.assertEqual({row[0] for row in rows}, names)
        for name, validated, definition in rows:
            self.assertTrue(validated, name)
            self.assertIn(", shg_id) REFERENCES users(id, shg_id)", definition)

    def test_cross_shg_audit_actor_rejected_and_same_shg_or_null_allowed(self):
        with self.connect() as db:
            try:
                shg, actor = db.execute("""
                    SELECT shg_id, id FROM users WHERE email = 'coordinator@synthetic.invalid'
                """).fetchone()
                outsider = db.execute("""
                    SELECT id FROM users WHERE email = 'isolation@synthetic.invalid'
                """).fetchone()[0]
                insert = "SELECT public.log_audit(%s, NULL, %s, 'test', 'shg', %s, NULL, NULL, NULL, NULL)"
                for allowed in (actor, None):
                    db.execute(insert, (shg, allowed, shg))
                with self.assertRaises(psycopg.errors.ForeignKeyViolation) as violation:
                    with db.transaction():
                        db.execute(insert, (shg, outsider, shg))
                self.assertEqual(violation.exception.diag.constraint_name, "fk_audit_actor_tenant")
            finally:
                db.rollback()

    def test_cross_shg_payment_recorder_and_reverser_are_rejected(self):
        with self.connect() as db:
            try:
                order, shg = db.execute("""
                    SELECT o.id, o.shg_id FROM orders o JOIN shgs s ON s.id=o.shg_id
                    WHERE s.registration_no='SYNTHETIC-DEMO-V1' ORDER BY o.id LIMIT 1
                """).fetchone()
                outsider = db.execute("""
                    SELECT id FROM users WHERE email='isolation@synthetic.invalid'
                """).fetchone()[0]
                actor = db.execute("""
                    SELECT id FROM users WHERE email='coordinator@synthetic.invalid'
                """).fetchone()[0]
                insert = """
                    INSERT INTO payments(shg_id, order_id, party, kind, amount, paid_at, recorded_by)
                    VALUES (%s, %s, 'customer', 'advance', 1, now(), %s) RETURNING id
                """
                with self.assertRaises(psycopg.errors.ForeignKeyViolation) as violation:
                    with db.transaction():
                        db.execute(insert, (shg, order, outsider))
                self.assertEqual(violation.exception.diag.constraint_name, "fk_payment_recorder_tenant")
                payment = db.execute(insert, (shg, order, actor)).fetchone()[0]
                with self.assertRaises(psycopg.errors.ForeignKeyViolation) as violation:
                    with db.transaction():
                        db.execute("""UPDATE payments SET voided_by=%s, voided_at=now(),
                                      void_reason='synthetic test' WHERE id=%s""", (outsider, payment))
                self.assertEqual(violation.exception.diag.constraint_name, "fk_payment_voider_tenant")
            finally:
                db.rollback()
