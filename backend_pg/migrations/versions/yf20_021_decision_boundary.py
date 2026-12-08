"""Bind privileged compensation and recovery evidence to their actual decisions."""

from alembic import op

revision = "yf20_021_decision_boundary"
down_revision = "yf20_020_workflow_evidence"


def upgrade():
    op.execute("""
        ALTER TABLE public.allocation_compensation_proposals ADD UNIQUE(id,shg_id);
        ALTER TABLE public.payout_proposals
            ADD COLUMN compensation_proposal_id bigint,
            ADD CONSTRAINT fk21_collective_compensation
                FOREIGN KEY (compensation_proposal_id,shg_id)
                REFERENCES public.allocation_compensation_proposals(id,shg_id);
        ALTER TABLE public.compensation_adjustment_authorizations
            ADD COLUMN collective_proposal_id bigint,
            ADD CONSTRAINT fk21_authorization_collective FOREIGN KEY (collective_proposal_id,shg_id)
                REFERENCES public.payout_proposals(id,shg_id),
            ADD CONSTRAINT ck21_authorization_collective CHECK (collective_proposal_id IS NOT NULL) NOT VALID;
        CREATE FUNCTION public.yf21_compensation_decision() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF TG_TABLE_NAME='payout_proposals' THEN
                IF NEW.compensation_proposal_id IS DISTINCT FROM OLD.compensation_proposal_id THEN
                    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Collective vote subject is immutable';
                END IF;
            ELSIF NOT EXISTS (
                SELECT 1 FROM public.payout_proposals p
                WHERE p.id=NEW.collective_proposal_id AND p.shg_id=NEW.shg_id
                  AND p.compensation_proposal_id=NEW.proposal_id
                  AND p.approved_at IS NOT NULL AND p.approved_at<=NEW.authorized_at
                  AND p.resolution_reference=NEW.approval_reference
            ) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Adjustment requires a collective decision for this proposal';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER yf21_freeze_vote_subject BEFORE UPDATE ON public.payout_proposals
            FOR EACH ROW EXECUTE FUNCTION public.yf21_compensation_decision();
        CREATE TRIGGER yf21_adjustment_decision BEFORE INSERT ON public.compensation_adjustment_authorizations
            FOR EACH ROW EXECUTE FUNCTION public.yf21_compensation_decision();

        CREATE TABLE public.recovery_candidate_consents (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            candidate_id bigint NOT NULL, plan_id bigint NOT NULL, shg_id bigint NOT NULL,
            actor_id bigint NOT NULL,
            confirmation_key text NOT NULL CHECK (btrim(confirmation_key)<>''),
            evidence_ref text NOT NULL CHECK (btrim(evidence_ref)<>''),
            recorded_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(candidate_id,actor_id,confirmation_key),
            UNIQUE(id,candidate_id,plan_id,shg_id),
            FOREIGN KEY(candidate_id,plan_id,shg_id) REFERENCES public.recovery_candidates(id,plan_id,shg_id),
            FOREIGN KEY(actor_id,shg_id) REFERENCES public.users(id,shg_id)
        );
        ALTER TABLE public.recovery_candidate_consents ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON public.recovery_candidate_consents FROM PUBLIC,yukti_runtime;
        CREATE TRIGGER yf21_immutable BEFORE UPDATE OR DELETE ON public.recovery_candidate_consents
            FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();
        CREATE FUNCTION public.yf21_freeze_consented_candidate() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
        BEGIN
            IF TG_TABLE_NAME='recovery_candidate_consents' THEN
                PERFORM 1 FROM public.recovery_candidates
                    WHERE id=NEW.candidate_id AND plan_id=NEW.plan_id AND shg_id=NEW.shg_id FOR UPDATE;
            ELSIF EXISTS (
                SELECT 1 FROM public.recovery_candidate_consents WHERE candidate_id=OLD.id
            ) AND (to_jsonb(NEW)-'updated_at'-'is_approved') IS DISTINCT FROM
                  (to_jsonb(OLD)-'updated_at'-'is_approved') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Consented recovery candidate is immutable';
            END IF;
            RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION public.yf21_freeze_consented_candidate() FROM PUBLIC,yukti_runtime;
        CREATE TRIGGER yf21_lock_consent_subject BEFORE INSERT ON public.recovery_candidate_consents
            FOR EACH ROW EXECUTE FUNCTION public.yf21_freeze_consented_candidate();
        CREATE TRIGGER yf21_freeze_consent_subject BEFORE UPDATE ON public.recovery_candidates
            FOR EACH ROW EXECUTE FUNCTION public.yf21_freeze_consented_candidate();
        ALTER TABLE public.recovery_execution_evidence
            ADD COLUMN consent_id bigint,
            ADD COLUMN execution_event_id bigint UNIQUE REFERENCES public.business_events(id),
            ADD CONSTRAINT fk21_execution_consent FOREIGN KEY(consent_id,candidate_id,plan_id,shg_id)
                REFERENCES public.recovery_candidate_consents(id,candidate_id,plan_id,shg_id),
            ADD CONSTRAINT ck21_execution_links CHECK(consent_id IS NOT NULL AND execution_event_id IS NOT NULL) NOT VALID;
        CREATE FUNCTION public.yf21_recovery_execution_links() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM public.recovery_candidate_consents c
                JOIN public.recovery_plans p ON p.id=c.plan_id AND p.shg_id=c.shg_id
                JOIN public.business_events e ON e.id=NEW.execution_event_id
                    AND e.shg_id=p.shg_id AND e.order_id=p.order_id
                    AND e.actor_id=NEW.approved_by AND e.event_type='recovery.executed'
                WHERE c.id=NEW.consent_id AND c.candidate_id=NEW.candidate_id
                    AND c.plan_id=NEW.plan_id AND c.shg_id=NEW.shg_id
                    AND c.evidence_ref=NEW.confirmation_reference AND c.recorded_at<=NEW.executed_at AND e.occurred_at=NEW.executed_at
                    AND e.payload->'candidate_id'=to_jsonb(NEW.candidate_id)
                    AND e.payload->'plan_id'=to_jsonb(NEW.plan_id)
                    AND e.payload->>'fingerprint'=NEW.verified_fingerprint
            ) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recovery evidence requires matching consent and execution event';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER yf21_execution_links BEFORE INSERT ON public.recovery_execution_evidence
            FOR EACH ROW EXECUTE FUNCTION public.yf21_recovery_execution_links();
    """)


def downgrade():
    raise RuntimeError("Use forward recovery to preserve linked decision history")
