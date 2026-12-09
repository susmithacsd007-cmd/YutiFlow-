"""Provide a coordinator-scoped cash snapshot without granting ledger access."""

from alembic import op

revision = "yf20_027_feasibility_cash"
down_revision = "yf20_026_order_quotations"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf27_cash_input()
        RETURNS TABLE(opened_at timestamptz,recorded_cash numeric,committed_expenses numeric,
                      committed_payouts numeric,available_cash numeric)
        LANGUAGE plpgsql SECURITY DEFINER STABLE SET search_path=pg_catalog,public AS $$
        BEGIN
            PERFORM public.yf20_transaction_actor();
            RETURN QUERY SELECT v.opened_at,v.recorded_cash,v.committed_expenses,v.committed_payouts,v.available_cash
                FROM public.v_cash_available v WHERE v.shg_id=public.yf20_tenant_id();
        END $$;
        REVOKE ALL ON FUNCTION public.yf27_cash_input() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf27_cash_input() TO yukti_runtime;
    """)


def downgrade():
    op.execute("DROP FUNCTION public.yf27_cash_input()")
