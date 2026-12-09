"""Scope member work reads and append-only responses to verified membership."""

from alembic import op

revision = "yf20_029_member_work"
down_revision = "yf20_028_confirmation_gate"


def upgrade():
    op.execute("""
        CREATE FUNCTION public.yf29_member_work(p_allocation bigint DEFAULT NULL)
        RETURNS SETOF jsonb LANGUAGE plpgsql SECURITY DEFINER STABLE SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id();
                actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
        BEGIN
            RETURN QUERY SELECT jsonb_build_object(
                'id',w.id,'status',w.status,'stage',t.name,'required_skill',t.required_skill,
                'equipment_requirement',t.equipment_requirement,'instructions',coalesce((
                    SELECT jsonb_agg(q.rule_text ORDER BY q.id)
                    FROM public.quality_checks q WHERE q.product_version_id=w.product_version_id),'[]'::jsonb),
                'assigned_quantity',w.assigned_qty::text,'assigned_hours',w.assigned_hours::text,
                'unit',v.finished_unit,'starts_at',w.starts_at,'task_deadline',w.ends_at,
                'delivery_deadline',o.due_at,
                'work_date',(w.starts_at AT TIME ZONE s.timezone)::date,
                'today',(now() AT TIME ZONE s.timezone)::date,
                'local_end_date',((w.ends_at-interval '1 microsecond') AT TIME ZONE s.timezone)::date,
                'pay_basis',w.pay_method,'pay_rate',w.pay_rate::text,'fixed_amount',w.fixed_amount::text,
                'pay_agreed_at',w.pay_agreed_at,'currency',s.currency,
                'response',(SELECT e.new_values->>'decision' FROM public.audit_events e
                    WHERE e.shg_id=scope AND e.entity_type='work_allocation' AND e.entity_id=w.id
                    AND e.action='member.work_response' ORDER BY e.id DESC LIMIT 1)
            )
            FROM public.work_allocations w JOIN public.members m ON m.id=w.member_id AND m.shg_id=w.shg_id
            JOIN public.worker_memberships wm ON wm.member_id=m.id AND wm.shg_id=m.shg_id
            JOIN public.users u ON u.id=m.user_id AND u.shg_id=m.shg_id
            JOIN public.product_tasks t ON t.id=w.task_id AND t.product_version_id=w.product_version_id
            JOIN public.product_versions v ON v.id=w.product_version_id AND v.shg_id=w.shg_id
            JOIN public.orders o ON o.id=w.order_id AND o.shg_id=w.shg_id
            JOIN public.shgs s ON s.id=w.shg_id
            WHERE w.shg_id=scope AND u.id=actor AND u.role='viewer' AND u.archived_at IS NULL
              AND m.archived_at IS NULL AND (p_allocation IS NULL OR w.id=p_allocation)
            ORDER BY w.starts_at,w.id;
        END $$;

        CREATE FUNCTION public.yf29_my_participation(p_day date)
        RETURNS TABLE(work_date date,state text,confirmed_minutes integer,blocks_new_work boolean)
        LANGUAGE sql SECURITY DEFINER STABLE SET search_path=pg_catalog,public AS $$
            SELECT local_day,coalesce(p.state,'pending'),p.confirmed_minutes,coalesce(p.blocks_new_work,false)
            FROM public.members m JOIN public.users u ON u.id=m.user_id AND u.shg_id=m.shg_id
            JOIN public.worker_memberships wm ON wm.member_id=m.id AND wm.shg_id=m.shg_id
            JOIN public.shgs s ON s.id=m.shg_id
            CROSS JOIN LATERAL (SELECT coalesce(p_day,(now() AT TIME ZONE s.timezone)::date) AS local_day) d
            LEFT JOIN public.worker_daily_participation p ON p.member_id=m.id AND p.shg_id=m.shg_id
                AND p.work_date=local_day
            WHERE m.shg_id=public.yf20_tenant_id() AND m.archived_at IS NULL AND u.role='viewer'
              AND u.archived_at IS NULL AND u.id=nullif(current_setting('yuktiflow.actor_id',true),'')::bigint
        $$;

        CREATE FUNCTION public.yf29_work_response(p_id bigint,p_member bigint,p_decision text,p_evidence text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id();
                actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
                assignment public.work_allocations; previous text; response_source text;
        BEGIN
            IF p_member IS NULL THEN
                response_source := 'direct';
            ELSE
                PERFORM public.yf20_transaction_actor();
                response_source := 'assisted';
            END IF;
            SELECT w.* INTO assignment FROM public.work_allocations w
                JOIN public.members m ON m.id=w.member_id AND m.shg_id=w.shg_id
                WHERE w.id=p_id AND w.shg_id=scope AND m.archived_at IS NULL
                  AND ((p_member IS NOT NULL AND m.id=p_member) OR
                       (p_member IS NULL AND m.user_id=actor AND EXISTS (
                           SELECT 1 FROM public.users u JOIN public.worker_memberships wm
                               ON wm.member_id=m.id AND wm.shg_id=m.shg_id
                           WHERE u.id=actor AND u.shg_id=scope AND u.role='viewer' AND u.archived_at IS NULL)))
                FOR UPDATE OF w;
            IF NOT FOUND THEN RETURN 'unavailable'; END IF;
            SELECT new_values->>'decision' INTO previous FROM public.audit_events
              WHERE shg_id=scope AND entity_type='work_allocation' AND entity_id=p_id
                AND action='member.work_response' ORDER BY id DESC LIMIT 1;
            IF previous IS NOT NULL THEN
                RETURN CASE WHEN previous=p_decision THEN 'recorded' ELSE 'conflict' END;
            END IF;
            IF assignment.status<>'planned' THEN RETURN 'conflict'; END IF;
            IF p_decision IS NULL OR p_decision NOT IN ('accept','reject')
                OR (p_member IS NOT NULL AND (nullif(btrim(p_evidence),'') IS NULL OR length(p_evidence)>500)) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Member confirmation evidence required';
            END IF;
            INSERT INTO public.audit_events(shg_id,actor_id,order_id,action,entity_type,entity_id,new_values)
              VALUES(scope,actor,assignment.order_id,'member.work_response','work_allocation',p_id,
                jsonb_build_object('member_id',assignment.member_id,'decision',p_decision,'source',response_source,
                    'confirmation_reference',p_evidence,'pay_basis',assignment.pay_method,'pay_rate',assignment.pay_rate,
                    'fixed_amount',assignment.fixed_amount,'pay_agreed_at',assignment.pay_agreed_at));
            RETURN 'recorded';
        END $$;
    """)
    for sig in ("yf29_member_work(bigint)", "yf29_my_participation(date)", "yf29_work_response(bigint,bigint,text,text)"):
        op.execute(f"REVOKE ALL ON FUNCTION public.{sig} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{sig} TO yukti_runtime")


def downgrade():
    raise RuntimeError("Use forward recovery to preserve member response evidence")

