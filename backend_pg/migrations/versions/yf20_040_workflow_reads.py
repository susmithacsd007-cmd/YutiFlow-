"""Scoped, refreshable order-to-payout workspace reads."""
from alembic import op

revision = "yf20_040_workflow_reads"
down_revision = "yf20_039_reconcile_funding"


def upgrade():
    op.execute("""
    CREATE FUNCTION public.yf40_workspace(p_order bigint) RETURNS jsonb
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    DECLARE scope bigint := public.yf20_tenant_id();
    BEGIN
      PERFORM public.yf20_transaction_actor();
      IF NOT EXISTS(SELECT 1 FROM public.orders WHERE id=p_order AND shg_id=scope AND planning_location_id IS NOT NULL)
        THEN RETURN NULL; END IF;
      RETURN jsonb_build_object(
        'offers',coalesce((SELECT jsonb_agg(to_jsonb(f)||jsonb_build_object('member_name',m.name,'terms',a.terms) ORDER BY f.id)
          FROM public.planned_piece_offers f JOIN public.members m ON m.id=f.member_id AND m.shg_id=f.shg_id
          JOIN public.initial_pay_approvals a ON a.id=f.approval_id AND a.shg_id=f.shg_id
          WHERE f.order_id=p_order AND f.shg_id=scope),'[]'::jsonb),
        'reports',coalesce((SELECT jsonb_agg((to_jsonb(r)-'payload_hash'-'idempotency_key'-'business_event_key')
          ||jsonb_build_object('member_name',m.name,'collections',coalesce((SELECT jsonb_agg(to_jsonb(c)
            ||jsonb_build_object('inspections',coalesce((SELECT jsonb_agg(to_jsonb(i) ORDER BY i.id)
              FROM public.production_inspections i WHERE i.collection_id=c.id AND i.shg_id=scope),'[]'::jsonb)) ORDER BY c.id)
            FROM public.production_collections c WHERE c.report_id=r.id AND c.shg_id=scope),'[]'::jsonb)) ORDER BY r.id)
          FROM public.production_reports r JOIN public.work_allocations w ON w.id=r.allocation_id AND w.shg_id=r.shg_id
          JOIN public.members m ON m.id=w.member_id AND m.shg_id=w.shg_id
          WHERE w.order_id=p_order AND r.shg_id=scope),'[]'::jsonb),
        'earnings',coalesce((SELECT jsonb_agg(jsonb_build_object('id',e.id,'inspection_id',e.evidence_inspection_id,
          'member_name',m.name,'amount',e.amount::text,'proposal_id',i.proposal_id,'item_id',i.id,
          'approved_at',p.approved_at,'policy_version',p.policy_version,
          'paid',coalesce((SELECT sum(CASE WHEN t.reverses_id IS NULL THEN t.amount ELSE -t.amount END)
            FROM public.payout_transactions t WHERE t.payout_item_id=i.id AND t.shg_id=scope),0)::text,
          'voters',coalesce((SELECT jsonb_agg(jsonb_build_object('member_id',v.member_id,'name',vm.name,'approves',b.approves) ORDER BY v.member_id)
            FROM public.payout_eligible_members v JOIN public.members vm ON vm.id=v.member_id AND vm.shg_id=v.shg_id
            LEFT JOIN public.payout_votes b ON b.proposal_id=v.proposal_id AND b.member_id=v.member_id AND b.shg_id=v.shg_id
            WHERE v.proposal_id=p.id AND v.shg_id=scope),'[]'::jsonb)) ORDER BY e.id)
          FROM public.verified_member_earnings e JOIN public.work_allocations w ON w.id=e.allocation_id AND w.shg_id=e.shg_id
          JOIN public.members m ON m.id=e.member_id AND m.shg_id=e.shg_id
          LEFT JOIN public.payout_items i ON i.earning_id=e.id AND i.shg_id=e.shg_id
          LEFT JOIN public.payout_proposals p ON p.id=i.proposal_id AND p.shg_id=i.shg_id
          WHERE w.order_id=p_order AND e.shg_id=scope),'[]'::jsonb));
    END $$;

    CREATE FUNCTION public.yf40_policies() RETURNS SETOF jsonb
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    BEGIN
      PERFORM public.yf20_transaction_actor();
      RETURN QUERY SELECT jsonb_build_object('version',f.version,'minimum_voters',f.minimum_voters,
        'minimum_yes_fraction',f.minimum_yes_fraction)
        FROM public.financial_policies f JOIN public.initial_pay_electorates e ON e.shg_id=f.shg_id AND e.policy_version=f.version
        WHERE f.shg_id=public.yf20_tenant_id() ORDER BY f.version DESC;
    END $$;

    CREATE FUNCTION public.yf40_my_batches() RETURNS SETOF jsonb
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
      SELECT jsonb_build_object('allocation_id',w.id,'batch_id',b.id,'order_id',w.order_id,
        'remaining',greatest(w.assigned_qty-coalesce((SELECT sum(r.quantity) FROM public.production_reports r
          WHERE r.allocation_id=w.id AND r.shg_id=w.shg_id),0),0)::text)
        FROM public.work_allocations w JOIN public.production_batches b ON b.order_item_id=w.order_item_id AND b.shg_id=w.shg_id
        WHERE w.shg_id=public.yf20_tenant_id() AND public.yf33_production_actor(w.id,NULL) IS NOT NULL
          AND w.status IN ('planned','active')
    $$;
    CREATE FUNCTION public.yf40_pay_decisions() RETURNS SETOF jsonb
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
      SELECT to_jsonb(a)||jsonb_build_object('task',t.name,'product',p.name,
        'own_vote',(SELECT v.approves FROM public.initial_pay_votes v WHERE v.approval_id=a.id AND v.shg_id=public.yf20_tenant_id()
          AND v.member_id=public.yf37_voter()),
        'voters',CASE WHEN public.yf37_voter() IS NULL THEN coalesce((SELECT jsonb_agg(jsonb_build_object(
          'member_id',m.id,'name',m.name,'approves',v.approves) ORDER BY m.id)
          FROM public.initial_pay_approvals full_a JOIN public.members m ON m.id=ANY(full_a.eligible_members) AND m.shg_id=full_a.shg_id
          LEFT JOIN public.initial_pay_votes v ON v.approval_id=full_a.id AND v.member_id=m.id AND v.shg_id=m.shg_id
          WHERE full_a.id=a.id AND full_a.shg_id=public.yf20_tenant_id()),'[]'::jsonb) ELSE '[]'::jsonb END)
      FROM public.yf31_list_pay() a JOIN public.product_tasks t ON t.id=a.task_id
      JOIN public.product_versions pv ON pv.id=a.product_version_id JOIN public.products p ON p.id=pv.product_id
    $$;
    CREATE FUNCTION public.yf40_my_ballots() RETURNS SETOF jsonb
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
      SELECT jsonb_build_object('id',p.id,'approved_at',p.approved_at,'own_vote',v.approves,
        'items',(SELECT jsonb_agg(jsonb_build_object('member_name',m.name,'amount',i.amount::text))
          FROM public.payout_items i JOIN public.members m ON m.id=i.member_id AND m.shg_id=i.shg_id
          WHERE i.proposal_id=p.id AND i.shg_id=p.shg_id))
      FROM public.payout_eligible_members e JOIN public.payout_proposals p ON p.id=e.proposal_id AND p.shg_id=e.shg_id
      LEFT JOIN public.payout_votes v ON v.proposal_id=e.proposal_id AND v.member_id=e.member_id AND v.shg_id=e.shg_id
      WHERE e.shg_id=public.yf20_tenant_id() AND e.member_id=public.yf37_voter() ORDER BY p.id DESC
    $$;
    REVOKE ALL ON FUNCTION public.yf40_pay_decisions(),public.yf40_my_ballots() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.yf40_pay_decisions(),public.yf40_my_ballots() TO yukti_runtime;
    REVOKE ALL ON FUNCTION public.yf40_workspace(bigint),public.yf40_policies(),public.yf40_my_batches() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION public.yf40_workspace(bigint),public.yf40_policies(),public.yf40_my_batches() TO yukti_runtime;
    """)


def downgrade():
    op.execute("DROP FUNCTION public.yf40_workspace(bigint),public.yf40_policies(),public.yf40_my_batches(),public.yf40_pay_decisions(),public.yf40_my_ballots()")
