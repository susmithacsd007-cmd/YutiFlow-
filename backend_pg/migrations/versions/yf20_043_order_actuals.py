"""Record revised actual revenue and costs for completed orders."""

from alembic import op


revision = "yf20_043_order_actuals"
down_revision = "yf20_042_workspace_products"


def upgrade():
    op.execute("""
        CREATE TABLE public.order_actuals (
            shg_id bigint NOT NULL,
            order_id bigint NOT NULL,
            revision integer NOT NULL CHECK (revision > 0),
            completed_on date NOT NULL,
            revenue numeric(16,2) NOT NULL CHECK (revenue >= 0),
            costs numeric(16,2) NOT NULL CHECK (costs >= 0),
            recorded_by bigint NOT NULL REFERENCES public.users(id),
            recorded_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (shg_id, order_id, revision),
            FOREIGN KEY (order_id, shg_id) REFERENCES public.orders(id, shg_id)
        );
        ALTER TABLE public.order_actuals ENABLE ROW LEVEL SECURITY;
        CREATE POLICY order_actuals_read ON public.order_actuals FOR SELECT TO yukti_runtime
            USING (shg_id = public.yf20_tenant_id());
        CREATE POLICY order_actuals_insert ON public.order_actuals FOR INSERT TO yukti_runtime
            WITH CHECK (shg_id = public.yf20_tenant_id() AND recorded_by = public.yf20_transaction_actor());
        REVOKE ALL ON public.order_actuals FROM PUBLIC;
        GRANT SELECT, INSERT ON public.order_actuals TO yukti_runtime;
    """)


def downgrade():
    op.execute("DROP TABLE public.order_actuals")
