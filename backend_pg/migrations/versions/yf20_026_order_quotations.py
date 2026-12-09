"""Enable revisioned B5 quotations without changing confirmation safeguards."""

from alembic import op

revision = "yf20_026_order_quotations"
down_revision = "yf20_025_inventory"


def upgrade():
    op.execute("""
        ALTER TABLE public.orders ADD COLUMN planning_location_id bigint,
            ADD FOREIGN KEY(planning_location_id,shg_id) REFERENCES public.stock_locations(id,shg_id);
        GRANT INSERT (planning_location_id,customer_contact,delivery_location,delivery_terms),
              UPDATE (planning_location_id,customer_contact,delivery_location,delivery_terms)
              ON public.orders TO yukti_runtime;
        GRANT SELECT ON public.order_quote_revisions TO yukti_runtime;
        GRANT INSERT (shg_id,order_id,revision,order_version,snapshot,created_by)
              ON public.order_quote_revisions TO yukti_runtime;
    """)


def downgrade():
    raise RuntimeError("Preserve recorded quotation evidence through forward recovery")
