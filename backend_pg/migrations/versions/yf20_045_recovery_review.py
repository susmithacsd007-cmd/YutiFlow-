"""Share a selected piece-work recovery option with its affected members."""

from alembic import op


revision = "yf20_045_recovery_review"
down_revision = "yf20_044_regional_languages"


def upgrade():
    op.execute("""
        ALTER TABLE public.disruption_events DROP CONSTRAINT disruption_events_type_check;
        ALTER TABLE public.disruption_events ADD CONSTRAINT disruption_events_type_check CHECK (type IN
            ('material_delay','material_shortage','member_unavailable','quality_failure','production_delay',
             'deadline_change','quantity_change','other'));

        -- The piece-work simulator returns one candidate per replacement member with the same label.
        ALTER TABLE public.recovery_candidates DROP CONSTRAINT recovery_candidates_plan_id_label_key;
        CREATE UNIQUE INDEX yf45_unique_recovery_label ON public.recovery_candidates(plan_id,label)
            WHERE (scenario_inputs->>'kind') IS DISTINCT FROM 'piece_withdrawal';

        CREATE TABLE public.recovery_member_reviews (
            candidate_id bigint PRIMARY KEY,
            plan_id bigint NOT NULL UNIQUE,
            shg_id bigint NOT NULL,
            shared_by bigint NOT NULL,
            shared_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY(candidate_id,plan_id,shg_id) REFERENCES public.recovery_candidates(id,plan_id,shg_id),
            FOREIGN KEY(shared_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        ALTER TABLE public.recovery_member_reviews ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON public.recovery_member_reviews FROM PUBLIC,yukti_runtime;

        CREATE FUNCTION public.yf45_share_recovery(p_candidate bigint) RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                choice public.recovery_candidates; plan public.recovery_plans; ord public.orders;
        BEGIN
            SELECT * INTO choice FROM public.recovery_candidates WHERE id=p_candidate AND shg_id=scope
                AND feasibility='feasible' AND scenario_inputs->>'kind'='piece_withdrawal';
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT * INTO plan FROM public.recovery_plans WHERE id=choice.plan_id AND shg_id=scope;
            SELECT * INTO ord FROM public.orders WHERE id=plan.order_id AND shg_id=scope FOR UPDATE;
            SELECT * INTO plan FROM public.recovery_plans WHERE id=choice.plan_id AND shg_id=scope FOR UPDATE;
            IF EXISTS(SELECT 1 FROM public.recovery_member_reviews WHERE candidate_id=choice.id) THEN RETURN choice.id; END IF;
            IF plan.status<>'open' OR ord.status<>'confirmed' OR plan.source_order_version<>ord.current_version
                OR (choice.scenario_inputs->>'starts_at')::timestamptz<=now()
                OR plan.input_fingerprint IS DISTINCT FROM public.yf20_recovery_fingerprint(scope,ord.id)
                OR EXISTS(SELECT 1 FROM public.recovery_member_reviews WHERE plan_id=plan.id) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Prepare a fresh recovery plan before sharing';
            END IF;
            UPDATE public.recovery_plans p SET status='rejected',reject_reason='Replaced by a new consent request'
                WHERE p.order_id=ord.id AND p.shg_id=scope AND p.id<>plan.id AND p.status='open'
                AND EXISTS(SELECT 1 FROM public.recovery_member_reviews s WHERE s.plan_id=p.id AND s.shg_id=scope);
            INSERT INTO public.recovery_member_reviews(candidate_id,plan_id,shg_id,shared_by)
                VALUES(choice.id,plan.id,scope,actor);
            RETURN choice.id;
        END $$;

        CREATE FUNCTION public.yf45_order_recovery(p_order bigint) RETURNS SETOF jsonb
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id();
        BEGIN
            PERFORM public.yf20_transaction_actor();
            RETURN QUERY SELECT jsonb_build_object('id',c.id,'plan_id',p.id,'status',
                CASE WHEN p.status='open' AND (p.source_order_version<>o.current_version
                    OR (c.scenario_inputs->>'starts_at')::timestamptz<=now()
                    OR p.input_fingerprint IS DISTINCT FROM public.yf20_recovery_fingerprint(scope,o.id))
                    THEN 'stale' ELSE p.status END,
                'source_member',source.name,'replacement',target.name,'starts_at',c.scenario_inputs->'starts_at',
                'completion',c.scenario_inputs->'completion','quantity',c.scenario_inputs->'quantity',
                'rate',c.scenario_inputs->'rate','source_consented',EXISTS(SELECT 1
                    FROM public.recovery_candidate_consents e WHERE e.candidate_id=c.id AND e.shg_id=scope
                    AND e.confirmation_key='piece-member:'||source.id),
                'replacement_consented',EXISTS(SELECT 1 FROM public.recovery_candidate_consents e
                    WHERE e.candidate_id=c.id AND e.shg_id=scope AND e.confirmation_key='piece-member:'||target.id))
            FROM public.recovery_member_reviews s JOIN public.recovery_plans p ON p.id=s.plan_id AND p.shg_id=s.shg_id
            JOIN public.recovery_candidates c ON c.id=s.candidate_id AND c.shg_id=s.shg_id
            JOIN public.orders o ON o.id=p.order_id AND o.shg_id=s.shg_id
            JOIN public.members source ON source.id=(c.scenario_inputs->>'source_member')::bigint AND source.shg_id=s.shg_id
            JOIN public.members target ON target.id=(c.scenario_inputs->>'member')::bigint AND target.shg_id=s.shg_id
            WHERE s.shg_id=scope AND p.order_id=p_order ORDER BY s.shared_at DESC,c.id DESC LIMIT 20;
        END $$;

        CREATE FUNCTION public.yf45_my_recovery() RETURNS SETOF jsonb
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); member bigint := public.yf37_voter();
        BEGIN
            IF member IS NULL THEN RETURN; END IF;
            RETURN QUERY SELECT jsonb_build_object('id',c.id,'order_no',o.order_no,
                'withdrawal',(c.scenario_inputs->>'source_member')::bigint=member,
                'starts_at',c.scenario_inputs->'starts_at','completion',c.scenario_inputs->'completion',
                'quantity',c.scenario_inputs->'quantity','rate',c.scenario_inputs->'rate',
                'consented',EXISTS(SELECT 1 FROM public.recovery_candidate_consents e
                    WHERE e.candidate_id=c.id AND e.shg_id=scope AND e.confirmation_key='piece-member:'||member))
            FROM public.recovery_member_reviews s JOIN public.recovery_plans p ON p.id=s.plan_id AND p.shg_id=s.shg_id
            JOIN public.recovery_candidates c ON c.id=s.candidate_id AND c.shg_id=s.shg_id
            JOIN public.orders o ON o.id=p.order_id AND o.shg_id=s.shg_id
            WHERE s.shg_id=scope AND member IN ((c.scenario_inputs->>'source_member')::bigint,(c.scenario_inputs->>'member')::bigint)
                AND p.status='open' AND o.status='confirmed' AND o.current_version=p.source_order_version
                AND (c.scenario_inputs->>'starts_at')::timestamptz>now()
                AND p.input_fingerprint=public.yf20_recovery_fingerprint(scope,o.id)
            ORDER BY s.shared_at DESC,c.id DESC LIMIT 30;
        END $$;

        CREATE FUNCTION public.yf45_unavailable(p_allocation bigint,p_reference text) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE member bigint := public.yf37_voter(); task jsonb;
        BEGIN
            IF member IS NULL THEN RETURN NULL; END IF;
            SELECT * INTO task FROM public.yf29_member_work(p_allocation);
            IF NOT FOUND THEN RETURN NULL; END IF;
            IF task->>'status' NOT IN ('planned','active') OR task->>'work_date'<task->>'today' THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Assignment is closed to availability updates';
            END IF;
            RETURN public.yf23_record_participation(member,(task->>'work_date')::date,'not_join',NULL,'direct',p_reference);
        END $$;

        REVOKE ALL ON FUNCTION public.yf45_share_recovery(bigint), public.yf45_order_recovery(bigint),
            public.yf45_my_recovery(), public.yf45_unavailable(bigint,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf45_share_recovery(bigint), public.yf45_order_recovery(bigint),
            public.yf45_my_recovery(), public.yf45_unavailable(bigint,text) TO yukti_runtime;
    """)


def downgrade():
    raise RuntimeError("Preserve recovery review and member consent records")
