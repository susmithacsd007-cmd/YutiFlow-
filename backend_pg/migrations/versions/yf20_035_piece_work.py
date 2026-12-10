"""Single-stage piece work confirmation and consent."""
from alembic import op

revision = "yf20_035_piece_work"
down_revision = "yf20_034_production_reads"


def upgrade():
    op.execute("""
        CREATE TABLE public.planned_piece_offers (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL,
            order_id bigint NOT NULL UNIQUE REFERENCES public.orders(id),
            item_id bigint NOT NULL REFERENCES public.order_items(id),
            approval_id bigint NOT NULL REFERENCES public.initial_pay_approvals(id),
            member_id bigint NOT NULL REFERENCES public.members(id),
            availability_id bigint NOT NULL REFERENCES public.member_availability(id),
            starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL,
            hours numeric(5,2) NOT NULL CHECK(hours>0),
            quantity numeric(14,3) NOT NULL CHECK(quantity>0),
            allocation_id bigint UNIQUE REFERENCES public.work_allocations(id),
            CHECK(ends_at>starts_at)
        );
        ALTER TABLE public.planned_piece_offers ENABLE ROW LEVEL SECURITY;
        CREATE FUNCTION public.yf35_order_gate() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF TG_OP='UPDATE' AND OLD.planning_location_id IS NOT NULL
                AND NEW.planning_location_id IS DISTINCT FROM OLD.planning_location_id THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Planning location is fixed';
            END IF;
            IF NEW.status<>'draft' AND (NEW.planning_location_id IS NOT NULL OR EXISTS(
                SELECT 1 FROM public.product_versions v WHERE v.id=NEW.product_version_id
                    AND v.shg_id=NEW.shg_id AND v.planning IS NOT NULL)) THEN
                IF TG_OP='UPDATE' AND OLD.status='draft' AND NEW.status='confirmed'
                    AND current_user=pg_get_userbyid((SELECT p.proowner FROM pg_proc p
                        WHERE p.oid='public.yf35_confirm(bigint,integer,text)'::regprocedure))
                    AND EXISTS(SELECT 1 FROM public.planned_piece_offers f WHERE f.order_id=NEW.id AND f.shg_id=NEW.shg_id)
                    THEN RETURN NEW; END IF;
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Use authorized planned order confirmation';
            END IF;
            RETURN NEW;
        END $$;

        CREATE FUNCTION public.yf35_capacity(p_scope bigint,p_member bigint,p_start timestamptz,p_end timestamptz,
            p_hours numeric,p_exclude bigint)
        RETURNS bigint LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        DECLARE worker bigint; zone text; day date; budget integer; availability bigint; used numeric;
        BEGIN
            SELECT s.timezone INTO zone FROM public.members m JOIN public.shgs s ON s.id=m.shg_id
                WHERE m.id=p_member AND m.shg_id=p_scope AND m.archived_at IS NULL FOR UPDATE OF m;
            SELECT worker_id INTO worker FROM public.worker_memberships WHERE member_id=p_member AND shg_id=p_scope;
            IF zone IS NULL OR worker IS NULL THEN RETURN NULL; END IF;
            PERFORM 1 FROM public.workers WHERE id=worker FOR UPDATE;
            day := (p_start AT TIME ZONE zone)::date;
            IF day<>((p_end-interval '1 microsecond') AT TIME ZONE zone)::date OR p_start<=now()
                OR public.yf23_other_work(worker,p_scope,day) THEN RETURN NULL; END IF;
            SELECT confirmed_minutes INTO budget FROM public.worker_daily_participation
                WHERE member_id=p_member AND shg_id=p_scope AND work_date=day AND state='join'
                    AND NOT blocks_new_work FOR UPDATE;
            SELECT id INTO availability FROM public.member_availability WHERE member_id=p_member AND status='confirmed'
                AND start_at<=p_start AND end_at>=p_end AND hours>=p_hours ORDER BY id LIMIT 1 FOR UPDATE;
            IF budget IS NULL OR availability IS NULL THEN RETURN NULL; END IF;
            IF EXISTS(SELECT 1 FROM public.planned_piece_offers f JOIN public.worker_memberships wm ON wm.member_id=f.member_id
                WHERE wm.worker_id=worker AND f.allocation_id IS NULL AND f.id IS DISTINCT FROM p_exclude
                    AND f.starts_at<p_end AND f.ends_at>p_start)
                OR EXISTS(SELECT 1 FROM public.work_allocations w JOIN public.worker_memberships wm ON wm.member_id=w.member_id
                WHERE wm.worker_id=worker AND w.status<>'cancelled' AND w.starts_at<p_end AND w.ends_at>p_start)
                THEN RETURN NULL; END IF;
            SELECT coalesce(sum(hours),0) INTO used FROM (
                SELECT f.hours FROM public.planned_piece_offers f WHERE f.member_id=p_member
                    AND f.allocation_id IS NULL AND f.id IS DISTINCT FROM p_exclude
                    AND (f.starts_at AT TIME ZONE zone)::date=day
                UNION ALL
                SELECT w.assigned_hours FROM public.work_allocations w WHERE w.member_id=p_member
                    AND w.status<>'cancelled' AND (w.starts_at AT TIME ZONE zone)::date=day
            ) commitments;
            IF (used+p_hours)*60>budget THEN RETURN NULL; END IF;
            RETURN availability;
        END $$;

        CREATE FUNCTION public.yf35_confirm(p_order bigint,p_revision integer,p_fingerprint text)
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                evaluation jsonb; slot jsonb; line jsonb; approval public.initial_pay_approvals;
                item bigint; task bigint; member bigint; availability bigint; offer bigint;
                start_time timestamptz; end_time timestamptz; hours numeric;
        BEGIN
            SELECT r.snapshot INTO evaluation FROM public.orders o JOIN public.order_quote_revisions r
                ON r.order_id=o.id AND r.shg_id=o.shg_id AND r.order_version=o.current_version
                WHERE o.id=p_order AND o.shg_id=scope AND o.status='draft' AND o.planning_location_id IS NOT NULL
                    AND r.revision=p_revision AND r.snapshot->>'fingerprint'=p_fingerprint
                    AND r.snapshot->>'status'='EVALUATION' FOR UPDATE OF o;
            IF evaluation IS NULL OR evaluation->>'verdict'<>'PROVEN_FEASIBLE'
                OR jsonb_array_length(evaluation->'schedule') IS DISTINCT FROM 1
                OR (SELECT count(*) FROM public.order_items WHERE order_id=p_order AND shg_id=scope)<>1 THEN
                RETURN NULL;
            END IF;
            slot := evaluation->'schedule'->0;
            item := split_part(slot->>'stage',':',1)::bigint;
            task := split_part(slot->>'stage',':',2)::bigint;
            member := (slot->>'member')::bigint;
            start_time := (slot->>'starts')::timestamptz;
            end_time := (slot->>'ends')::timestamptz;
            hours := extract(epoch FROM end_time-start_time)/3600;
            SELECT a.* INTO approval FROM public.initial_pay_approvals a JOIN public.product_tasks t ON t.id=a.task_id
                JOIN public.order_items i ON i.product_version_id=a.product_version_id AND i.id=item
                WHERE a.task_id=task AND a.shg_id=scope AND i.order_id=p_order AND a.approved_at IS NOT NULL
                    AND t.kind='active' AND t.is_final AND t.predecessor_id IS NULL AND a.terms=t.proposed_pay
                    AND a.terms->>'basis'='piece' AND a.terms->>'piece_basis'='starts'
                    AND (t.required_skill IS NULL OR EXISTS(SELECT 1 FROM public.member_skills
                        WHERE member_id=member AND skill_name=t.required_skill))
                ORDER BY a.policy_version DESC LIMIT 1;
            IF NOT FOUND OR hours<=0 OR abs(hours-round(hours,2))>0.000000001 THEN RETURN NULL; END IF;
            SELECT snapshot->'lines'->0 INTO line FROM public.order_quote_revisions WHERE order_id=p_order
                AND shg_id=scope AND revision=(evaluation->>'quote_revision')::integer;
            PERFORM public.yf32_stage_resources(p_order,p_revision,p_fingerprint);
            availability := public.yf35_capacity(scope,member,start_time,end_time,round(hours,2),NULL);
            IF availability IS NULL THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Work capacity changed';
            END IF;
            INSERT INTO public.planned_piece_offers(shg_id,order_id,item_id,approval_id,member_id,availability_id,
                starts_at,ends_at,hours,quantity)
                VALUES(scope,p_order,item,approval.id,member,availability,start_time,end_time,round(hours,2),
                    (line#>>'{production_estimate,planned_starts}')::numeric) RETURNING id INTO offer;
            UPDATE public.orders SET status='confirmed',confirmed_at=now(),confirmed_by=actor,current_version=current_version+1
                WHERE id=p_order AND shg_id=scope;
            RETURN offer;
        END $$;
        DROP TRIGGER aa_yf28_planned_confirmation ON public.orders;
        CREATE TRIGGER aa_yf28_planned_confirmation BEFORE INSERT OR UPDATE ON public.orders
            FOR EACH ROW EXECUTE FUNCTION public.yf35_order_gate();

        REVOKE ALL ON FUNCTION public.yf35_capacity(bigint,bigint,timestamptz,timestamptz,numeric,bigint),
            public.yf35_confirm(bigint,integer,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf35_confirm(bigint,integer,text) TO yukti_runtime;

        CREATE FUNCTION public.yf35_accept(p_offer bigint,p_member bigint,p_evidence text)
        RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
                offer public.planned_piece_offers; approval public.initial_pay_approvals;
                allocation bigint; batch bigint;
        BEGIN
            IF p_member IS NOT NULL THEN
                PERFORM public.yf20_transaction_actor();
                IF nullif(btrim(p_evidence),'') IS NULL OR length(p_evidence)>500 THEN RETURN NULL; END IF;
            END IF;
            SELECT f.* INTO offer FROM public.planned_piece_offers f
                JOIN public.members m ON m.id=f.member_id AND m.shg_id=f.shg_id
                JOIN public.users u ON u.id=actor AND u.shg_id=f.shg_id AND u.archived_at IS NULL
                WHERE f.id=p_offer AND f.shg_id=scope AND m.archived_at IS NULL
                AND (m.id=p_member OR (p_member IS NULL AND u.role='viewer' AND m.user_id=u.id))
                FOR UPDATE OF f;
            IF NOT FOUND THEN RETURN NULL; END IF;
            SELECT id INTO STRICT batch FROM public.production_batches WHERE order_item_id=offer.item_id AND shg_id=scope;
            IF offer.allocation_id IS NOT NULL THEN
                RETURN jsonb_build_object('allocation_id',offer.allocation_id,'batch_id',batch);
            END IF;
            PERFORM 1 FROM public.orders WHERE id=offer.order_id AND shg_id=scope AND status='confirmed' FOR SHARE;
            IF NOT FOUND OR public.yf35_capacity(scope,offer.member_id,offer.starts_at,offer.ends_at,offer.hours,offer.id)
                IS DISTINCT FROM offer.availability_id THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Work offer capacity changed';
            END IF;
            SELECT * INTO STRICT approval FROM public.initial_pay_approvals WHERE id=offer.approval_id AND shg_id=scope;
            IF NOT EXISTS(SELECT 1 FROM public.product_tasks t WHERE t.id=approval.task_id
                AND (t.required_skill IS NULL OR EXISTS(SELECT 1 FROM public.member_skills s
                    WHERE s.member_id=offer.member_id AND s.skill_name=t.required_skill))) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Member no longer meets task requirements';
            END IF;
            INSERT INTO public.work_allocations(shg_id,order_id,order_item_id,member_id,task_id,availability_id,
                starts_at,ends_at,assigned_qty,assigned_hours,pay_method,pay_rate,pay_agreed_note)
                VALUES(scope,offer.order_id,offer.item_id,offer.member_id,approval.task_id,offer.availability_id,
                    offer.starts_at,offer.ends_at,offer.quantity,offer.hours,'unit',(approval.terms->>'rate')::numeric,
                    'Accepted offer '||offer.id) RETURNING id INTO allocation;
            UPDATE public.planned_piece_offers SET allocation_id=allocation WHERE id=offer.id;
            INSERT INTO public.audit_events(shg_id,actor_id,order_id,action,entity_type,entity_id,new_values)
                VALUES(scope,actor,offer.order_id,'member.work_response','work_allocation',allocation,
                    jsonb_build_object('decision','accept','offer_id',offer.id,'approval_id',approval.id,
                        'confirmation_reference',p_evidence,'source',CASE WHEN p_member IS NULL THEN 'direct' ELSE 'assisted' END));
            RETURN jsonb_build_object('allocation_id',allocation,'batch_id',batch);
        END $$;

        CREATE FUNCTION public.yf35_alloc_eligibility() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF NEW.order_item_id IS NULL THEN
                SELECT id INTO NEW.order_item_id FROM public.order_items WHERE order_id=NEW.order_id
                    AND shg_id=NEW.shg_id AND is_legacy_line;
            END IF;
            IF EXISTS(SELECT 1 FROM public.order_items WHERE id=NEW.order_item_id AND order_id=NEW.order_id
                AND shg_id=NEW.shg_id AND is_legacy_line) THEN RETURN NEW; END IF;
            IF TG_OP='INSERT' AND current_user=pg_get_userbyid((SELECT p.proowner FROM pg_proc p
                WHERE p.oid='public.yf35_accept(bigint,bigint,text)'::regprocedure))
                AND EXISTS(SELECT 1 FROM public.planned_piece_offers f WHERE f.order_id=NEW.order_id
                    AND f.item_id=NEW.order_item_id AND f.shg_id=NEW.shg_id AND f.member_id=NEW.member_id
                    AND f.allocation_id IS NULL) THEN RETURN NEW; END IF;
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Use binding work offer acceptance';
        END $$;
        DROP TRIGGER trg_wa_legacy_item ON public.work_allocations;
        CREATE TRIGGER trg_wa_legacy_item BEFORE INSERT OR UPDATE OF order_item_id,order_id ON public.work_allocations
            FOR EACH ROW EXECUTE FUNCTION public.yf35_alloc_eligibility();

        CREATE FUNCTION public.yf35_guard_hold() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        BEGIN
            IF NEW.status IN ('planned','active') AND EXISTS(
                SELECT 1 FROM public.planned_piece_offers f
                JOIN public.worker_memberships offered ON offered.member_id=f.member_id
                JOIN public.worker_memberships actual ON actual.worker_id=offered.worker_id AND actual.member_id=NEW.member_id
                WHERE f.allocation_id IS NULL AND f.ends_at>=now() AND f.order_id<>NEW.order_id
                    AND (f.availability_id=NEW.availability_id OR (f.starts_at<NEW.ends_at AND f.ends_at>NEW.starts_at))
            ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Capacity is held for an open work offer'; END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER zz_yf35_guard_hold BEFORE INSERT OR UPDATE OF availability_id,member_id,starts_at,ends_at,status,assigned_hours
            ON public.work_allocations FOR EACH ROW EXECUTE FUNCTION public.yf35_guard_hold();
        REVOKE ALL ON FUNCTION public.yf35_accept(bigint,bigint,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf35_accept(bigint,bigint,text) TO yukti_runtime;

        CREATE FUNCTION public.yf35_my_offers() RETURNS SETOF jsonb
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
            SELECT jsonb_build_object('id',f.id,'order_id',f.order_id,'task',t.name,'starts_at',f.starts_at,
                'deadline',f.ends_at,'quantity',f.quantity,'minutes',f.hours*60,
                'rate',a.terms->>'rate','expected_earnings',f.quantity*(a.terms->>'rate')::numeric)
            FROM public.planned_piece_offers f JOIN public.initial_pay_approvals a ON a.id=f.approval_id
            JOIN public.product_tasks t ON t.id=a.task_id
            JOIN public.members m ON m.id=f.member_id AND m.shg_id=f.shg_id
            JOIN public.users u ON u.id=m.user_id AND u.shg_id=m.shg_id
            WHERE f.shg_id=public.yf20_tenant_id() AND u.role='viewer' AND u.archived_at IS NULL
                AND m.archived_at IS NULL AND f.allocation_id IS NULL AND f.starts_at>now()
                AND u.id=nullif(current_setting('yuktiflow.actor_id',true),'')::bigint
            ORDER BY f.starts_at,f.id
        $$;
        REVOKE ALL ON FUNCTION public.yf35_my_offers() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.yf35_my_offers() TO yukti_runtime;
    """)


def downgrade():
    raise RuntimeError("Preserve confirmed orders and consent evidence")
