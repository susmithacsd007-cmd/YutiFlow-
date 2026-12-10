"""Coordinator-scoped production progress and verified work reads."""

from alembic import op

revision = "yf20_034_production_reads"
down_revision = "yf20_033_production"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf34_item_progress(p_order bigint)
        RETURNS TABLE(order_item_id bigint,planned numeric,reported numeric,collected numeric,
            accepted numeric,rejected numeric,rework_pending numeric)
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id();
        BEGIN
            PERFORM public.yf20_transaction_actor();
            RETURN QUERY
SELECT i.id AS order_item_id,i.quantity AS planned,
            coalesce(progress.reported,0) AS reported,coalesce(progress.collected,0) AS collected,
            coalesce(progress.accepted,0) AS accepted,coalesce(progress.rejected,0) AS rejected,
            coalesce(progress.rework_pending,0) AS rework_pending
        FROM order_items i
        LEFT JOIN LATERAL (
            SELECT sum(r.quantity) AS reported,
                sum((SELECT sum(c.quantity) FROM production_collections c WHERE c.report_id=r.id)) AS collected,
                sum(outcomes.accepted) AS accepted,sum(outcomes.rejected) AS rejected,
                sum(outcomes.rework_pending) AS rework_pending
            FROM production_reports r
            JOIN work_allocations w ON w.id=r.allocation_id AND w.shg_id=r.shg_id
            JOIN product_tasks t ON t.id=w.task_id AND t.is_final
            CROSS JOIN LATERAL (
                SELECT sum(q.accepted) AS accepted,sum(q.rejected) AS rejected,
                    sum(q.rework-CASE WHEN q.reinspection_of_id IS NULL THEN 0
                        ELSE q.accepted+q.rejected+q.rework END) AS rework_pending
                FROM production_inspections q JOIN production_collections c ON c.id=q.collection_id
                WHERE c.report_id=r.id
            ) outcomes
            WHERE r.shg_id=i.shg_id AND r.order_item_id=i.id
        ) progress ON true
        WHERE i.shg_id=scope AND i.order_id=p_order ORDER BY i.id;
        END $$;

        CREATE FUNCTION public.yf34_verified_work(p_order bigint)
        RETURNS TABLE(inspection_id bigint,report_id bigint,allocation_id bigint,member_id bigint,
            order_item_id bigint,task_id bigint,pay_method text,pay_rate numeric,fixed_amount numeric,
            pay_agreed_at timestamptz,accepted numeric,inspected_at timestamptz)
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id();
        BEGIN
            PERFORM public.yf20_transaction_actor();
            RETURN QUERY
SELECT i.id AS inspection_id,r.id AS report_id,w.id AS allocation_id,w.member_id,w.order_item_id,
            w.task_id,w.pay_method,w.pay_rate,w.fixed_amount,w.pay_agreed_at,i.accepted,i.inspected_at
        FROM production_inspections i JOIN production_collections c ON c.id=i.collection_id AND c.shg_id=i.shg_id
        JOIN production_reports r ON r.id=c.report_id AND r.shg_id=c.shg_id
        JOIN work_allocations w ON w.id=r.allocation_id AND w.shg_id=r.shg_id
        WHERE i.shg_id=scope AND w.order_id=p_order AND i.accepted>0 ORDER BY i.id;
        END $$;

        REVOKE ALL ON FUNCTION public.yf34_item_progress(bigint),public.yf34_verified_work(bigint) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf34_item_progress(bigint),public.yf34_verified_work(bigint) TO yukti_runtime;
    """)


def downgrade():
    op.execute("DROP FUNCTION public.yf34_item_progress(bigint),public.yf34_verified_work(bigint)")
