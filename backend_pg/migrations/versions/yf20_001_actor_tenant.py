"""Require same-SHG actors on existing operational records.

Revision ID: yf20_001_actor_tenant
Revises: existing PostgreSQL schema with legacy migrations 001 and 002
"""

from alembic import op

revision = "yf20_001_actor_tenant"
down_revision = None
branch_labels = None
depends_on = None

# The legacy scalar foreign keys remain in place so downgrade restores the
# original behavior. NULL continues to represent an unattributed action.
foreign_keys = (
    ("audit_events", "actor_id", "fk_audit_actor_tenant"),
    ("material_lots", "verified_by", "fk_lot_verifier_tenant"),
    ("material_reservations", "created_by", "fk_reservation_creator_tenant"),
    ("orders", "confirmed_by", "fk_order_confirmer_tenant"),
    ("orders", "settled_by", "fk_order_settler_tenant"),
    ("payments", "recorded_by", "fk_payment_recorder_tenant"),
    ("payments", "voided_by", "fk_payment_voider_tenant"),
    ("product_versions", "published_by", "fk_version_publisher_tenant"),
)


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    # Require the verified legacy migration baseline without stamping it or
    # attempting to create its tables on an empty database.
    op.execute("""
        DO $migration$
        BEGIN
            IF to_regclass('public.order_items') IS NULL
               OR NOT EXISTS (
                   SELECT 1 FROM pg_catalog.pg_constraint
                   WHERE conrelid = to_regclass('public.disruption_events')
                     AND conname = 'fk_disruption_order_tenant'
                     AND contype = 'f' AND convalidated
               ) THEN
                RAISE EXCEPTION 'Apply and verify the YuktiFlow legacy schema through migration 002 first';
            END IF;
        END
        $migration$
    """)
    for table, column, name in foreign_keys:
        op.execute(
            f"ALTER TABLE public.{table} ADD CONSTRAINT {name} "
            f"FOREIGN KEY ({column}, shg_id) REFERENCES public.users (id, shg_id) NOT VALID"
        )
    for table, _, name in foreign_keys:
        op.execute(f"ALTER TABLE public.{table} VALIDATE CONSTRAINT {name}")


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table, _, name in reversed(foreign_keys):
        op.drop_constraint(name, table, schema="public", type_="foreignkey")
