"""Add scoped workforce operations and preserve outstanding commitments."""

from alembic import op

revision = "yf20_023_workforce"
down_revision = "yf20_022_shg_onboarding"


def upgrade():
    op.execute("""
        ALTER TABLE public.members ADD COLUMN preferred_language text,
            ADD COLUMN accessibility_notes text;
        ALTER TABLE public.worker_daily_participation ADD COLUMN blocks_new_work boolean NOT NULL DEFAULT false;

        GRANT INSERT (shg_id,name,phone,work_mode,preferred_language,accessibility_notes),
            UPDATE (name,phone,work_mode,preferred_language,accessibility_notes)
            ON public.members TO yukti_runtime;
        GRANT INSERT (member_id,skill_name,proficiency) ON public.member_skills TO yukti_runtime;
        GRANT SELECT ON public.worker_daily_participation TO yukti_runtime;

        CREATE FUNCTION public.yf23_auth_account(p_email text)
        RETURNS TABLE(id bigint,shg_id bigint,full_name text,password_hash text,role text,archived_at timestamptz)
        LANGUAGE sql SECURITY DEFINER STABLE SET search_path=pg_catalog,public AS $$
            SELECT u.id,u.shg_id,u.full_name,u.password_hash,u.role,u.archived_at
            FROM public.users u WHERE lower(u.email)=p_email AND u.archived_at IS NULL
            AND (u.role='coordinator' OR (u.role='viewer' AND EXISTS (
                SELECT 1 FROM public.members m JOIN public.worker_memberships wm ON wm.member_id=m.id
                WHERE m.user_id=u.id AND m.shg_id=u.shg_id AND m.archived_at IS NULL)))
        $$;

        CREATE FUNCTION public.yf23_member_status(p_member bigint,p_active boolean)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE actor bigint := public.yf20_transaction_actor(); scope bigint := public.yf20_tenant_id(); changed bigint;
        BEGIN
            PERFORM 1 FROM public.members WHERE id=p_member AND shg_id=scope FOR UPDATE;
            IF NOT FOUND THEN RETURN false; END IF;
            IF NOT p_active AND (
                EXISTS (SELECT 1 FROM public.work_allocations WHERE member_id=p_member AND status IN ('planned','active'))
                OR EXISTS (SELECT 1 FROM public.worker_daily_participation p JOIN public.shgs s ON s.id=p.shg_id
                    WHERE p.member_id=p_member AND p.state='join' AND p.work_date >= (now() AT TIME ZONE s.timezone)::date)
            ) THEN
                RAISE EXCEPTION USING ERRCODE='P2301', MESSAGE='Member has unresolved commitments';
            END IF;
            UPDATE public.members SET archived_at=CASE WHEN p_active THEN NULL ELSE now() END
                WHERE id=p_member AND (archived_at IS NULL) IS DISTINCT FROM p_active RETURNING id INTO changed;
            IF changed IS NOT NULL THEN
                INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id,new_values)
                VALUES(scope,actor,'member.status','member',p_member,jsonb_build_object('active',p_active));
            END IF;
            RETURN true;
        END $$;

        CREATE FUNCTION public.yf23_other_work(p_worker bigint,p_scope bigint,p_day date)
        RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog,public AS $$
            SELECT EXISTS (SELECT 1 FROM public.worker_daily_participation
                WHERE worker_id=p_worker AND work_date=p_day AND (state='join' OR blocks_new_work) AND shg_id<>p_scope)
            OR EXISTS (
                SELECT 1 FROM public.worker_memberships wm JOIN public.shgs s ON s.id=wm.shg_id
                JOIN public.work_allocations w ON w.member_id=wm.member_id AND w.shg_id=wm.shg_id
                WHERE wm.worker_id=p_worker AND wm.shg_id<>p_scope AND w.status IN ('planned','active')
                AND w.starts_at < ((p_day+1)::timestamp AT TIME ZONE s.timezone)
                AND w.ends_at > (p_day::timestamp AT TIME ZONE s.timezone)
            )
        $$;
        REVOKE ALL ON FUNCTION public.yf23_other_work(bigint,bigint,date) FROM PUBLIC;

        CREATE FUNCTION public.yf23_worker_busy(p_member bigint,p_date date)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); worker bigint;
        BEGIN
            PERFORM public.yf20_transaction_actor();
            SELECT wm.worker_id INTO worker FROM public.worker_memberships wm
                JOIN public.members m ON m.id=wm.member_id
                WHERE wm.member_id=p_member AND wm.shg_id=scope AND m.archived_at IS NULL;
            IF worker IS NULL THEN RETURN NULL; END IF;
            RETURN public.yf23_other_work(worker,scope,p_date);
        END $$;

        CREATE FUNCTION public.yf23_record_participation(p_member bigint,p_date date,p_state text,p_minutes integer,
                                                            p_source text,p_evidence text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id();
                actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
                worker bigint; zone text; prior public.worker_daily_participation%ROWTYPE;
                day_start timestamptz; day_end timestamptz; committed numeric; hold boolean; requested text := p_state; requested_minutes integer := p_minutes;
        BEGIN
            IF p_source='assisted' THEN
                PERFORM public.yf20_transaction_actor();
            ELSIF p_source IS DISTINCT FROM 'direct' OR actor IS NULL
                OR NOT EXISTS (SELECT 1 FROM public.members m JOIN public.users u ON u.id=m.user_id
                    WHERE m.id=p_member AND m.shg_id=scope AND u.id=actor AND u.shg_id=scope
                    AND m.archived_at IS NULL AND u.archived_at IS NULL) THEN
                RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Participation actor is unauthorized';
            END IF;
            SELECT wm.worker_id,s.timezone INTO worker,zone
              FROM public.members m JOIN public.worker_memberships wm ON wm.member_id=m.id
              JOIN public.shgs s ON s.id=m.shg_id
              WHERE m.id=p_member AND m.shg_id=scope AND m.archived_at IS NULL FOR UPDATE OF m;
            IF worker IS NULL THEN RETURN 'unavailable'; END IF;
            IF p_date IS NULL OR p_date<(now() AT TIME ZONE zone)::date OR p_state IS NULL
                OR p_state NOT IN ('join','not_join','pending')
                OR nullif(btrim(p_evidence),'') IS NULL OR length(p_evidence)>500
                OR (p_state='join' AND (p_minutes IS NULL OR p_minutes NOT BETWEEN 1 AND 1440))
                OR (p_state<>'join' AND p_minutes IS NOT NULL) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Invalid daily participation';
            END IF;
            PERFORM 1 FROM public.workers WHERE id=worker FOR UPDATE;
            IF p_state='join' AND public.yf23_other_work(worker,scope,p_date) THEN
                RETURN 'busy';
            END IF;
            SELECT * INTO prior FROM public.worker_daily_participation
                WHERE worker_id=worker AND shg_id=scope AND work_date=p_date;
            day_start := p_date::timestamp AT TIME ZONE zone;
            day_end := (p_date+1)::timestamp AT TIME ZONE zone;
            SELECT coalesce(sum(assigned_hours*60),0) INTO committed
                FROM public.work_allocations WHERE member_id=p_member AND status IN ('planned','active')
                    AND starts_at<day_end AND ends_at>day_start;
            hold := committed>0 AND (p_state<>'join' OR p_minutes<committed);
            IF hold AND prior.state IS DISTINCT FROM 'join' THEN
                -- Legacy work may predate daily participation. Preserve the obligation without inventing a JOIN.
                p_state := 'pending';
                p_minutes := NULL;
            ELSIF hold THEN
                p_state := prior.state;
                p_minutes := prior.confirmed_minutes;
            END IF;
            INSERT INTO public.worker_daily_participation
                (worker_id,shg_id,member_id,work_date,state,confirmed_minutes,recorded_by,blocks_new_work)
                VALUES(worker,scope,p_member,p_date,p_state,p_minutes,actor,hold)
                ON CONFLICT(worker_id,shg_id,work_date) DO UPDATE SET
                    state=EXCLUDED.state,confirmed_minutes=EXCLUDED.confirmed_minutes,
                    recorded_by=EXCLUDED.recorded_by,recorded_at=now(),blocks_new_work=EXCLUDED.blocks_new_work;
            INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id,new_values)
                VALUES(scope,actor,'member.participation','member',p_member,
                    jsonb_build_object('date',p_date,'state',p_state,'minutes',p_minutes,'source',p_source,
                                       'evidence',p_evidence,'requested_state',requested,'requested_minutes',requested_minutes,'blocks_new_work',hold));
            IF hold AND NOT coalesce(prior.blocks_new_work,false) THEN
                INSERT INTO public.disruption_events(order_id,type,affected_member_id,effective_from,effective_to,
                    raw_message,entered_by,shg_id)
                SELECT DISTINCT order_id,'member_unavailable',p_member,day_start,day_end,p_evidence,actor,scope
                FROM public.work_allocations WHERE member_id=p_member AND status IN ('planned','active')
                    AND starts_at<day_end AND ends_at>day_start;
            END IF;
            RETURN CASE WHEN hold THEN 'obligations_retained' ELSE p_state END;
        END $$;

        CREATE FUNCTION public.yf23_guard_allocation_day() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE zone text; inactive boolean; worker bigint; scope bigint; first_day date; last_day date;
        BEGIN
            IF NEW.status NOT IN ('planned','active') THEN RETURN NEW; END IF;
            IF TG_OP='UPDATE' AND OLD.status IN ('planned','active')
                AND (NEW.member_id,NEW.starts_at,NEW.ends_at,NEW.assigned_hours,NEW.assigned_qty)
                IS NOT DISTINCT FROM (OLD.member_id,OLD.starts_at,OLD.ends_at,OLD.assigned_hours,OLD.assigned_qty)
                THEN RETURN NEW; END IF;
            SELECT s.timezone,m.archived_at IS NOT NULL,m.shg_id INTO zone,inactive,scope
                FROM public.members m JOIN public.shgs s ON s.id=m.shg_id WHERE m.id=NEW.member_id FOR UPDATE OF m;
            first_day := (NEW.starts_at AT TIME ZONE zone)::date;
            last_day := ((NEW.ends_at-interval '1 microsecond') AT TIME ZONE zone)::date;
            SELECT worker_id INTO worker FROM public.worker_memberships WHERE member_id=NEW.member_id;
            IF worker IS NOT NULL THEN PERFORM 1 FROM public.workers WHERE id=worker FOR UPDATE; END IF;
            IF inactive OR EXISTS (SELECT 1 FROM public.worker_daily_participation
                WHERE member_id=NEW.member_id AND (state='not_join' OR blocks_new_work)
                    AND work_date BETWEEN first_day AND last_day)
                OR (worker IS NOT NULL AND EXISTS (
                    SELECT 1 FROM generate_series(0,last_day-first_day) AS days(offset_days)
                    WHERE public.yf23_other_work(worker,scope,first_day+offset_days)
                )) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Member is unavailable for new work';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER aa_yf23_allocation_day BEFORE INSERT OR UPDATE ON public.work_allocations
            FOR EACH ROW EXECUTE FUNCTION public.yf23_guard_allocation_day();
    """)
    for signature in (
        "yf23_auth_account(text)", "yf23_member_status(bigint,boolean)",
        "yf23_worker_busy(bigint,date)", "yf23_record_participation(bigint,date,text,integer,text,text)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{signature} TO yukti_runtime")
    op.execute("REVOKE ALL ON FUNCTION public.yf23_guard_allocation_day() FROM PUBLIC")


def downgrade():
    raise RuntimeError("Use forward recovery to preserve workforce history and evidence")
