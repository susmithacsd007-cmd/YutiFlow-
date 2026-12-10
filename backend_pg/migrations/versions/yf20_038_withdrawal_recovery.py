"""Reassign only unreported units of an accepted piece-work allocation."""

from alembic import op

revision = "yf20_038_withdrawal_recovery"
down_revision = "yf20_037_piece_payout"


def upgrade():
    op.execute("""
        ALTER TABLE public.planned_piece_offers DROP CONSTRAINT planned_piece_offers_order_id_key;
        CREATE UNIQUE INDEX yf38_one_pending_piece_offer ON public.planned_piece_offers(order_id) WHERE allocation_id IS NULL;

        CREATE FUNCTION public.yf38_stock_covers(p_scope bigint,p_order bigint,p_completion timestamptz) RETURNS boolean
        LANGUAGE sql STABLE SET search_path=pg_catalog,public AS $$
            SELECT NOT EXISTS(
                SELECT 1 FROM public.material_reservations r JOIN public.v_reservation_balance b ON b.id=r.id
                WHERE r.shg_id=p_scope AND r.order_id=p_order AND r.qty_reserved-b.qty_consumed >
                    (SELECT coalesce(sum(c.remaining),0) FROM public.v_lot_claim_balance c
                    JOIN public.material_lots l ON l.id=c.lot_id AND l.shg_id=c.shg_id
                    WHERE c.reservation_id=r.id AND r.status='active' AND l.status='verified'
                        AND coalesce(l.quality_status,'accepted')='accepted' AND l.available_at<=now()
                        AND (l.expires_at IS NULL OR l.expires_at>p_completion))
            )
        $$;
        REVOKE ALL ON FUNCTION public.yf38_stock_covers(bigint,bigint,timestamptz) FROM PUBLIC;

        CREATE FUNCTION public.yf38_simulate(p_order bigint,p_allocation bigint) RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                ord public.orders; work public.work_allocations; task public.product_tasks; offer public.planned_piece_offers;
                shortage record; slot record; plan bigint; candidate bigint; fingerprint text;
                starts timestamptz; ends timestamptz; hours numeric; available bigint; reason text;
                scenarios jsonb := '[]'::jsonb; terms jsonb;
        BEGIN
            SELECT * INTO ord FROM public.orders WHERE id=p_order AND shg_id=scope FOR UPDATE;
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT * INTO work FROM public.work_allocations WHERE id=p_allocation AND shg_id=scope AND order_id=p_order FOR UPDATE;
            SELECT * INTO offer FROM public.planned_piece_offers WHERE allocation_id=p_allocation AND shg_id=scope;
            SELECT * INTO task FROM public.product_tasks WHERE id=work.task_id;
            SELECT * INTO shortage FROM public.yf36_unfinished_work(p_order) WHERE allocation_id=p_allocation AND withdrawn;
            IF ord.status<>'confirmed' OR offer.id IS NULL OR shortage.remaining IS NULL OR work.pay_method<>'unit'
                OR task.duration_basis<>'per_unit' OR task.setup_hours<>0 OR NOT task.is_final THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Supported withdrawn piece allocation required';
            END IF;
            hours := shortage.remaining*task.hours_per_unit;
            IF hours<=0 OR hours<>round(hours,2) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Remaining work requires unsupported scheduling precision';
            END IF;
            fingerprint := public.yf20_recovery_fingerprint(scope,p_order);
            INSERT INTO public.recovery_plans(shg_id,order_id,label,source_order_version,input_fingerprint,created_by)
                VALUES(scope,p_order,'Piece-work withdrawal',ord.current_version,fingerprint,actor) RETURNING id INTO plan;
            FOR slot IN SELECT DISTINCT ON (m.id) m.id AS member,a.id AS availability,a.start_at,a.end_at
                FROM public.members m JOIN public.member_availability a ON a.member_id=m.id
                WHERE m.shg_id=scope AND m.id<>work.member_id AND m.archived_at IS NULL
                    AND a.status='confirmed' AND a.end_at>work.starts_at AND a.start_at<ord.due_at
                    AND (task.required_skill IS NULL OR EXISTS(SELECT 1 FROM public.member_skills k
                        WHERE k.member_id=m.id AND k.skill_name=task.required_skill))
                    AND (m.work_mode='hybrid' OR m.work_mode=(SELECT work_mode FROM public.members WHERE id=work.member_id))
                ORDER BY m.id,a.start_at,a.id
            LOOP
                starts := greatest(slot.start_at,work.starts_at);
                ends := starts+hours*interval '1 hour';
                available := public.yf35_capacity(scope,slot.member,starts,ends,hours,NULL);
                reason := CASE WHEN ends>ord.due_at THEN 'Would exceed the existing delivery deadline'
                    WHEN NOT public.yf38_stock_covers(scope,p_order,ends) THEN 'Reserved materials do not cover the replacement window'
                    WHEN available IS NULL THEN 'Confirmed net capacity is insufficient for the full remaining quantity' END;
                terms := jsonb_build_object('schema_version',1,'kind','piece_withdrawal','source',work.id,
                    'source_member',work.member_id,'member',slot.member,'availability',available,'starts_at',starts,
                    'completion',ends,'quantity',shortage.remaining,'hours',hours,'rate',work.pay_rate,
                    'additional_cost',0,'deadline',ord.due_at,'deadline_impact_seconds',greatest(0,extract(epoch FROM ends-ord.due_at)),
                    'reason',reason);
                INSERT INTO public.recovery_candidates(shg_id,plan_id,label,scenario_inputs,required_confirmations,
                    max_on_time_qty,limiting_constraint,extra_cost,feasibility)
                    VALUES(scope,plan,'Reassign remaining units',terms,jsonb_build_array(work.member_id,slot.member),
                        CASE WHEN reason IS NULL THEN shortage.remaining ELSE 0 END,reason,0,
                        CASE WHEN reason IS NULL THEN 'feasible' ELSE 'infeasible' END) RETURNING id INTO candidate;
                scenarios := scenarios||jsonb_build_array(terms||jsonb_build_object('id',candidate,
                    'feasibility',CASE WHEN reason IS NULL THEN 'feasible' ELSE 'infeasible' END));
            END LOOP;
            RETURN jsonb_build_object('plan_id',plan,'fingerprint',fingerprint,'remaining',shortage.remaining,
                'alternatives',scenarios,'reason',CASE WHEN scenarios='[]'::jsonb THEN 'No eligible replacement with a confirmed window' END);
        END $$;

        CREATE FUNCTION public.yf38_consent(p_candidate bigint,p_member bigint,p_reference text) RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
                member bigint; choice public.recovery_candidates; prior public.recovery_candidate_consents; consent bigint;
        BEGIN
            IF p_member IS NULL THEN member := public.yf37_voter();
            ELSE PERFORM public.yf20_transaction_actor(); member := p_member; END IF;
            SELECT c.* INTO choice FROM public.recovery_candidates c JOIN public.recovery_plans p ON p.id=c.plan_id AND p.shg_id=c.shg_id
                JOIN public.members m ON m.id=member AND m.shg_id=c.shg_id AND m.archived_at IS NULL
                WHERE c.id=p_candidate AND c.shg_id=scope AND c.feasibility='feasible' AND p.status='open'
                    AND c.scenario_inputs->>'kind'='piece_withdrawal'
                    AND member IN ((c.scenario_inputs->>'source_member')::bigint,(c.scenario_inputs->>'member')::bigint)
                FOR UPDATE OF c;
            IF NOT FOUND THEN RETURN NULL; END IF;
            IF nullif(btrim(p_reference),'') IS NULL OR length(p_reference)>500 THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Consent reference required';
            END IF;
            SELECT * INTO prior FROM public.recovery_candidate_consents WHERE candidate_id=p_candidate AND shg_id=scope
                AND confirmation_key='piece-member:'||member;
            IF FOUND THEN
                IF prior.evidence_ref<>p_reference OR prior.actor_id<>actor THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Consent evidence is immutable';
                END IF;
                RETURN prior.id;
            END IF;
            INSERT INTO public.recovery_candidate_consents(candidate_id,plan_id,shg_id,actor_id,confirmation_key,evidence_ref)
                VALUES(p_candidate,choice.plan_id,scope,actor,'piece-member:'||member,p_reference) RETURNING id INTO consent;
            RETURN consent;
        END $$;

        CREATE FUNCTION public.yf38_execute(p_candidate bigint,p_key text,p_approval text) RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                plan public.recovery_plans; choice public.recovery_candidates; ord public.orders;
                work public.work_allocations; offer public.planned_piece_offers;
                consent public.recovery_candidate_consents; terms jsonb; prior jsonb; response jsonb;
                remaining numeric; target bigint; availability bigint; replacement bigint; new_offer bigint; event bigint;
                at_time timestamptz := clock_timestamp();
        BEGIN
            SELECT * INTO choice FROM public.recovery_candidates WHERE id=p_candidate AND shg_id=scope
                AND scenario_inputs->>'kind'='piece_withdrawal' AND feasibility='feasible';
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT * INTO plan FROM public.recovery_plans WHERE id=choice.plan_id AND shg_id=scope;
            SELECT * INTO ord FROM public.orders WHERE id=plan.order_id AND shg_id=scope FOR UPDATE;
            SELECT * INTO plan FROM public.recovery_plans WHERE id=choice.plan_id AND shg_id=scope FOR UPDATE;
            SELECT new_values INTO prior FROM public.audit_events WHERE shg_id=scope AND action='recovery.piece_executed'
                AND entity_id=plan.id;
            IF FOUND THEN
                IF prior->>'key'=p_key AND prior->>'approval'=p_approval AND prior->>'candidate'=p_candidate::text
                    AND prior->>'actor'=actor::text THEN RETURN prior->'result'; END IF;
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recovery already executed';
            END IF;
            IF nullif(btrim(p_approval),'') IS NULL OR length(p_approval)>500 OR nullif(btrim(p_key),'') IS NULL
                OR ord.status<>'confirmed' OR plan.status<>'open' OR ord.current_version<>plan.source_order_version THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Current order and coordinator approval required';
            END IF;
            SELECT * INTO choice FROM public.recovery_candidates WHERE id=p_candidate AND shg_id=scope FOR UPDATE;
            terms := choice.scenario_inputs;
            target := (terms->>'member')::bigint;
            SELECT * INTO work FROM public.work_allocations WHERE id=(terms->>'source')::bigint
                AND shg_id=scope AND order_id=ord.id FOR UPDATE;
            SELECT * INTO offer FROM public.planned_piece_offers WHERE allocation_id=work.id AND shg_id=scope;
            PERFORM 1 FROM public.materials WHERE shg_id=scope AND id IN (
                SELECT material_id FROM public.material_reservations WHERE order_id=ord.id AND shg_id=scope
            ) ORDER BY id FOR UPDATE;
            PERFORM 1 FROM public.material_lots WHERE shg_id=scope AND id IN (
                SELECT c.lot_id FROM public.material_lot_commitments c JOIN public.material_reservations r ON r.id=c.reservation_id
                WHERE r.order_id=ord.id AND r.shg_id=scope
            ) ORDER BY id FOR UPDATE;
            PERFORM 1 FROM public.members WHERE shg_id=scope AND id IN (work.member_id,target) ORDER BY id FOR UPDATE;
            availability := public.yf35_capacity(scope,target,(terms->>'starts_at')::timestamptz,
                (terms->>'completion')::timestamptz,(terms->>'hours')::numeric,NULL);
            SELECT w.remaining INTO remaining FROM public.yf36_unfinished_work(ord.id) w WHERE w.allocation_id=work.id AND w.withdrawn;
            IF remaining IS DISTINCT FROM (terms->>'quantity')::numeric OR offer.id IS NULL
                OR plan.input_fingerprint IS DISTINCT FROM public.yf20_recovery_fingerprint(scope,ord.id)
                OR availability IS NULL OR availability IS DISTINCT FROM (terms->>'availability')::bigint
                OR NOT public.yf38_stock_covers(scope,ord.id,(terms->>'completion')::timestamptz)
                OR NOT EXISTS(SELECT 1 FROM public.product_tasks t WHERE t.id=work.task_id AND
                    (t.required_skill IS NULL OR EXISTS(SELECT 1 FROM public.member_skills WHERE member_id=target AND skill_name=t.required_skill))) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recovery candidate is stale or no longer feasible';
            END IF;
            SELECT * INTO consent FROM public.recovery_candidate_consents WHERE candidate_id=p_candidate AND shg_id=scope
                AND confirmation_key='piece-member:'||target;
            IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM public.recovery_candidate_consents WHERE candidate_id=p_candidate
                AND shg_id=scope AND confirmation_key='piece-member:'||work.member_id) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Both affected members must consent';
            END IF;
            INSERT INTO public.business_events(shg_id,event_type,occurred_at,order_id,actor_id,deduplication_key,payload)
                VALUES(scope,'recovery.executed',at_time,ord.id,actor,'piece-recovery:'||plan.id,
                    jsonb_build_object('plan_id',plan.id,'candidate_id',p_candidate,'fingerprint',plan.input_fingerprint))
                RETURNING id INTO event;
            INSERT INTO public.recovery_execution_evidence(plan_id,candidate_id,shg_id,approved_by,executed_at,
                idempotency_key,verified_fingerprint,confirmation_reference,consent_id,execution_event_id)
                VALUES(plan.id,p_candidate,scope,actor,at_time,'b8:'||scope||':'||p_key,
                    plan.input_fingerprint,consent.evidence_ref,consent.id,event);
            UPDATE public.work_allocations SET status='cancelled' WHERE id=work.id;
            INSERT INTO public.planned_piece_offers(shg_id,order_id,item_id,approval_id,member_id,availability_id,
                starts_at,ends_at,hours,quantity)
                VALUES(scope,ord.id,work.order_item_id,offer.approval_id,target,availability,
                    (terms->>'starts_at')::timestamptz,(terms->>'completion')::timestamptz,(terms->>'hours')::numeric,remaining)
                RETURNING id INTO new_offer;
            INSERT INTO public.work_allocations(shg_id,order_id,order_item_id,member_id,task_id,availability_id,
                starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate,pay_agreed_note)
                VALUES(scope,ord.id,work.order_item_id,target,work.task_id,availability,
                    (terms->>'starts_at')::timestamptz,(terms->>'completion')::timestamptz,remaining,
                    (terms->>'hours')::numeric,'unit',work.pay_rate,'Recovery consent '||consent.id) RETURNING id INTO replacement;
            UPDATE public.planned_piece_offers SET allocation_id=replacement WHERE id=new_offer;
            UPDATE public.recovery_plans SET status='approved',approved_at=at_time,approved_by=actor,
                idempotency_key='b8:'||scope||':'||p_key
                WHERE id=plan.id AND shg_id=scope;
            response := jsonb_build_object('plan_id',plan.id,'allocation_id',replacement,'quantity',remaining,
                'batch_id',(SELECT id FROM public.production_batches WHERE order_item_id=work.order_item_id AND shg_id=scope));
            INSERT INTO public.audit_events(shg_id,actor_id,order_id,action,entity_type,entity_id,new_values) VALUES
                (scope,consent.actor_id,ord.id,'member.work_response','work_allocation',replacement,
                    jsonb_build_object('decision','accept','source','recovery_consent','consent_id',consent.id)),
                (scope,actor,ord.id,'recovery.piece_executed','recovery_plan',plan.id,
                    jsonb_build_object('key',p_key,'approval',p_approval,'actor',actor,'candidate',p_candidate,'result',response));
            RETURN response;
        END $$;

        CREATE OR REPLACE FUNCTION public.yf20_guard_recovery_cutover() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF NEW.status='approved' AND (TG_OP='INSERT' OR OLD.status IS DISTINCT FROM 'approved') THEN
                IF TG_OP='UPDATE' AND current_user=pg_get_userbyid((SELECT p.proowner FROM pg_proc p
                    WHERE p.oid='public.yf38_execute(bigint,text,text)'::regprocedure))
                    AND EXISTS(SELECT 1 FROM public.recovery_execution_evidence e WHERE e.plan_id=NEW.id AND e.shg_id=NEW.shg_id
                        AND e.approved_by=NEW.approved_by AND e.idempotency_key=NEW.idempotency_key) THEN RETURN NEW; END IF;
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Recovery approval requires server-side revalidation and atomic application';
            END IF;
            RETURN NEW;
        END $$;

        CREATE FUNCTION public.yf38_candidate(p_candidate bigint) RETURNS jsonb
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
            SELECT c.scenario_inputs||jsonb_build_object('id',c.id,'order_id',p.order_id,'status',p.status)
            FROM public.recovery_candidates c JOIN public.recovery_plans p ON p.id=c.plan_id AND p.shg_id=c.shg_id
            WHERE c.id=p_candidate AND c.shg_id=public.yf20_tenant_id() AND c.scenario_inputs->>'kind'='piece_withdrawal'
                AND c.feasibility='feasible' AND public.yf37_voter() IN (
                    (c.scenario_inputs->>'source_member')::bigint,(c.scenario_inputs->>'member')::bigint)
        $$;
    """)
    for signature in ("yf38_simulate(bigint,bigint)", "yf38_consent(bigint,bigint,text)",
                      "yf38_execute(bigint,text,text)", "yf38_candidate(bigint)"):
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{signature} TO yukti_runtime")


def downgrade():
    raise RuntimeError("Preserve executed recovery and member consent history")
