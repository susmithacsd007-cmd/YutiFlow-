"""Read scoped assignment progress for the coordinator risk scan."""

from alembic import op

revision = "yf20_036_risk_evidence"
down_revision = "yf20_035_piece_work"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf36_unfinished_work(p_order bigint)
        RETURNS TABLE(allocation_id bigint,member_id bigint,ends_at timestamptz,remaining numeric,
                      withdrawn boolean,work_date date)
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id();
        BEGIN
            PERFORM public.yf20_transaction_actor();
            RETURN QUERY
            SELECT w.id,w.member_id,w.ends_at,w.assigned_qty-reported.total,
                m.archived_at IS NOT NULL OR coalesce(p.state='not_join' OR p.blocks_new_work,false),
                (w.starts_at AT TIME ZONE s.timezone)::date
            FROM public.work_allocations w JOIN public.shgs s ON s.id=w.shg_id
            JOIN public.members m ON m.id=w.member_id AND m.shg_id=w.shg_id
            LEFT JOIN public.worker_daily_participation p ON p.member_id=w.member_id AND p.shg_id=w.shg_id
                AND p.work_date=(w.starts_at AT TIME ZONE s.timezone)::date
            CROSS JOIN LATERAL (
                SELECT coalesce(sum(r.quantity),0)+coalesce((
                    SELECT sum(e.reported_qty) FROM public.production_events e WHERE e.allocation_id=w.id
                        AND e.shg_id=w.shg_id AND e.voided_at IS NULL AND e.rework_of_id IS NULL
                ),0) AS total
                FROM public.production_reports r WHERE r.allocation_id=w.id AND r.shg_id=w.shg_id
            ) reported
            WHERE w.shg_id=scope AND w.order_id=p_order AND w.status IN ('planned','active')
                AND w.assigned_qty>reported.total ORDER BY w.id;
        END $$;
        REVOKE ALL ON FUNCTION public.yf36_unfinished_work(bigint) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf36_unfinished_work(bigint) TO yukti_runtime;
    """)


def downgrade():
    op.execute("DROP FUNCTION public.yf36_unfinished_work(bigint)")
