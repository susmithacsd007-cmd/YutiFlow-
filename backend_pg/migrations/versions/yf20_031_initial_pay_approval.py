"""Reusable collective approval for initial work rates, separate from payouts."""

from alembic import op

revision = "yf20_031_initial_pay_approval"
down_revision = "yf20_030_commitment_writer"


def upgrade():
    op.execute("""
        CREATE TABLE public.initial_pay_electorates (
            shg_id bigint NOT NULL, policy_version integer NOT NULL,
            eligible_members bigint[] NOT NULL CHECK(cardinality(eligible_members)>0),
            resolution_reference text NOT NULL CHECK(btrim(resolution_reference)<>''),
            PRIMARY KEY(shg_id,policy_version),
            FOREIGN KEY(shg_id,policy_version) REFERENCES public.financial_policies(shg_id,version)
        );
        CREATE TABLE public.initial_pay_approvals (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            shg_id bigint NOT NULL, policy_version integer NOT NULL, task_id bigint NOT NULL,
            product_version_id bigint NOT NULL, terms jsonb NOT NULL CHECK(jsonb_typeof(terms)='object'),
            eligible_members bigint[] NOT NULL CHECK(cardinality(eligible_members)>0),
            quorum integer NOT NULL CHECK(quorum>0),
            yes_fraction numeric NOT NULL CHECK(yes_fraction>0 AND yes_fraction<=1),
            resolution_reference text NOT NULL, proposed_by bigint NOT NULL,
            proposed_at timestamptz NOT NULL DEFAULT now(), approved_at timestamptz,
            UNIQUE(id,shg_id), UNIQUE(shg_id,task_id,policy_version),
            FOREIGN KEY(shg_id,policy_version) REFERENCES public.initial_pay_electorates(shg_id,policy_version),
            FOREIGN KEY(product_version_id,shg_id) REFERENCES public.product_versions(id,shg_id),
            FOREIGN KEY(task_id,product_version_id) REFERENCES public.product_tasks(id,product_version_id),
            FOREIGN KEY(proposed_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE TABLE public.initial_pay_votes (
            approval_id bigint NOT NULL, shg_id bigint NOT NULL, member_id bigint NOT NULL,
            actor_id bigint NOT NULL, approves boolean NOT NULL, evidence text,
            recorded_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(approval_id,member_id),
            FOREIGN KEY(approval_id,shg_id) REFERENCES public.initial_pay_approvals(id,shg_id),
            FOREIGN KEY(member_id,shg_id) REFERENCES public.members(id,shg_id),
            FOREIGN KEY(actor_id,shg_id) REFERENCES public.users(id,shg_id)
        );

        ALTER TABLE public.initial_pay_electorates ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.initial_pay_approvals ENABLE ROW LEVEL SECURITY;
        ALTER TABLE public.initial_pay_votes ENABLE ROW LEVEL SECURITY;
        CREATE TRIGGER yf31_freeze_electorates BEFORE UPDATE OR DELETE ON public.initial_pay_electorates
            FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();
        CREATE TRIGGER yf31_freeze_votes BEFORE UPDATE OR DELETE ON public.initial_pay_votes
            FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();
        CREATE FUNCTION public.yf31_freeze_pay_terms() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF TG_OP='DELETE' OR OLD.approved_at IS NOT NULL OR NEW.approved_at IS NULL
                OR (to_jsonb(NEW)-'approved_at') IS DISTINCT FROM (to_jsonb(OLD)-'approved_at') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Initial pay evidence is immutable';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER yf31_freeze_pay_terms BEFORE UPDATE OR DELETE ON public.initial_pay_approvals
            FOR EACH ROW EXECUTE FUNCTION public.yf31_freeze_pay_terms();

        CREATE FUNCTION public.yf31_propose_pay(p_task bigint,p_policy integer)
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id(); actor bigint := public.yf20_transaction_actor();
                task public.product_tasks; cfg record; result bigint;
        BEGIN
            SELECT t.* INTO task FROM public.product_tasks t JOIN public.product_versions v ON v.id=t.product_version_id
                WHERE t.id=p_task AND v.shg_id=scope AND v.status='published' AND v.archived_at IS NULL
                    AND t.kind='active' AND t.proposed_pay IS NOT NULL;
            IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='P3101', MESSAGE='Published task unavailable'; END IF;
            SELECT e.eligible_members,e.resolution_reference,f.minimum_voters,f.minimum_yes_fraction INTO cfg
                FROM public.initial_pay_electorates e JOIN public.financial_policies f
                ON f.shg_id=e.shg_id AND f.version=e.policy_version
                WHERE e.shg_id=scope AND e.policy_version=p_policy;
            IF NOT FOUND OR cfg.minimum_voters IS NULL OR cfg.minimum_yes_fraction IS NULL
               OR cardinality(cfg.eligible_members)<cfg.minimum_voters
               OR cardinality(cfg.eligible_members)<>(SELECT count(DISTINCT m.id) FROM public.members m
                   WHERE m.shg_id=scope AND m.archived_at IS NULL AND m.id=ANY(cfg.eligible_members)) THEN
                RAISE EXCEPTION USING ERRCODE='P3102', MESSAGE='Approved voting policy and valid roster required';
            END IF;
            INSERT INTO public.initial_pay_approvals(shg_id,policy_version,task_id,product_version_id,terms,
                eligible_members,quorum,yes_fraction,resolution_reference,proposed_by)
                VALUES(scope,p_policy,p_task,task.product_version_id,task.proposed_pay,cfg.eligible_members,
                       cfg.minimum_voters,cfg.minimum_yes_fraction,cfg.resolution_reference,actor)
                ON CONFLICT(shg_id,task_id,policy_version) DO NOTHING RETURNING id INTO result;
            IF result IS NULL THEN
                SELECT id INTO result FROM public.initial_pay_approvals
                    WHERE shg_id=scope AND task_id=p_task AND policy_version=p_policy;
            END IF;
            RETURN result;
        END $$;

        CREATE FUNCTION public.yf31_vote_pay(p_approval bigint,p_approves boolean,p_member bigint,p_evidence text)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        DECLARE scope bigint := public.yf20_tenant_id();
                actor bigint := nullif(current_setting('yuktiflow.actor_id',true),'')::bigint;
                member bigint; proposal public.initial_pay_approvals; prior boolean;
                votes integer; yes_votes integer;
        BEGIN
            IF p_approves IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Vote required'; END IF;
            IF p_member IS NULL THEN
                SELECT m.id INTO member FROM public.members m
                JOIN public.users u ON u.id=m.user_id AND u.shg_id=m.shg_id
                JOIN public.worker_memberships wm ON wm.member_id=m.id AND wm.shg_id=m.shg_id
                WHERE m.shg_id=scope AND u.id=actor AND u.role='viewer' AND u.archived_at IS NULL AND m.archived_at IS NULL;
            ELSE
                PERFORM public.yf20_transaction_actor();
                IF nullif(btrim(p_evidence),'') IS NULL OR length(p_evidence)>500 THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Assisted vote requires confirmation evidence';
                END IF;
                SELECT m.id INTO member FROM public.members m
                WHERE m.id=p_member AND m.shg_id=scope AND m.archived_at IS NULL;
            END IF;
            SELECT * INTO proposal FROM public.initial_pay_approvals
                WHERE id=p_approval AND shg_id=scope FOR UPDATE;
            IF NOT FOUND OR member IS NULL OR NOT (member=ANY(proposal.eligible_members)) THEN
                RAISE EXCEPTION USING ERRCODE='P3101', MESSAGE='Eligible proposal unavailable';
            END IF;
            SELECT approves INTO prior FROM public.initial_pay_votes WHERE approval_id=p_approval AND member_id=member;
            IF FOUND THEN
                IF prior IS DISTINCT FROM p_approves THEN
                    RAISE EXCEPTION USING ERRCODE='P3103', MESSAGE='Vote already recorded';
                END IF;
                RETURN proposal.approved_at IS NOT NULL;
            END IF;
            IF proposal.approved_at IS NOT NULL THEN
                RAISE EXCEPTION USING ERRCODE='P3103', MESSAGE='Decision already approved';
            END IF;
            INSERT INTO public.initial_pay_votes(approval_id,shg_id,member_id,actor_id,approves,evidence)
                VALUES(p_approval,scope,member,actor,p_approves,p_evidence);
            SELECT count(*),count(*) FILTER(WHERE approves) INTO votes,yes_votes
                FROM public.initial_pay_votes WHERE approval_id=p_approval;
            IF votes>=proposal.quorum AND yes_votes>=votes*proposal.yes_fraction THEN
                UPDATE public.initial_pay_approvals SET approved_at=now() WHERE id=p_approval;
                INSERT INTO public.audit_events(shg_id,actor_id,action,entity_type,entity_id,new_values)
                    VALUES(scope,actor,'initial_pay.approved','initial_pay_approval',p_approval,
                           jsonb_build_object('policy_version',proposal.policy_version,'terms',proposal.terms));
                RETURN true;
            END IF;
            RETURN false;
        END $$;

        CREATE FUNCTION public.yf31_list_pay()
        RETURNS TABLE(id bigint,task_id bigint,product_version_id bigint,policy_version integer,
                      terms jsonb,approved_at timestamptz)
        LANGUAGE sql SECURITY DEFINER STABLE SET search_path=pg_catalog,public AS $$
            SELECT a.id,a.task_id,a.product_version_id,a.policy_version,a.terms,a.approved_at
              FROM public.initial_pay_approvals a JOIN public.users u ON u.shg_id=a.shg_id
              WHERE a.shg_id=public.yf20_tenant_id() AND u.archived_at IS NULL
              AND u.id=nullif(current_setting('yuktiflow.actor_id',true),'')::bigint
              AND (u.role='coordinator' OR EXISTS (SELECT 1 FROM public.members m
                    JOIN public.worker_memberships wm ON wm.member_id=m.id AND wm.shg_id=m.shg_id
                    WHERE m.user_id=u.id AND m.shg_id=a.shg_id AND m.archived_at IS NULL
                      AND m.id=ANY(a.eligible_members))) ORDER BY a.id
        $$;
    """)
    for signature in ("yf31_propose_pay(bigint,integer)", "yf31_vote_pay(bigint,boolean,bigint,text)", "yf31_list_pay()"):
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{signature} TO yukti_runtime")


def downgrade():
    raise RuntimeError("Preserve collective compensation approval history")
