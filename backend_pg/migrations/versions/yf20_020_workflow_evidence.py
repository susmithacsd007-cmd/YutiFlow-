"""Add typed evidence links for future privileged transactional writers."""

from alembic import op

revision = "yf20_020_workflow_evidence"
down_revision = "yf20_019_financial_evidence"


def upgrade():
    op.execute("""
        ALTER TABLE public.order_quote_revisions ADD UNIQUE(shg_id,order_id,revision,order_version);
        ALTER TABLE public.order_items ADD UNIQUE(id,order_id,shg_id);
        ALTER TABLE public.material_reservations ADD UNIQUE(id,order_item_id,shg_id);
        CREATE TABLE public.order_commitment_proofs (
            shg_id bigint NOT NULL, order_id bigint NOT NULL, order_item_id bigint NOT NULL,
            quote_revision integer NOT NULL, order_version integer NOT NULL,
            reservation_id bigint, allocation_id bigint,
            CHECK (num_nonnulls(reservation_id,allocation_id)=1),
            UNIQUE(reservation_id), UNIQUE(allocation_id),
            FOREIGN KEY (shg_id,order_id,quote_revision,order_version)
                REFERENCES public.order_quote_revisions(shg_id,order_id,revision,order_version),
            FOREIGN KEY(order_item_id,order_id,shg_id) REFERENCES public.order_items(id,order_id,shg_id),
            FOREIGN KEY(reservation_id,order_item_id,shg_id)
                REFERENCES public.material_reservations(id,order_item_id,shg_id),
            FOREIGN KEY(allocation_id,order_item_id,shg_id)
                REFERENCES public.work_allocations(id,order_item_id,shg_id)
        );
        CREATE INDEX ON public.order_commitment_proofs(shg_id,order_id,quote_revision,order_item_id);

        ALTER TABLE public.compensation_member_consents ADD UNIQUE(proposal_id,shg_id,member_id);
        CREATE TABLE public.compensation_adjustment_authorizations (
            proposal_id bigint PRIMARY KEY, shg_id bigint NOT NULL, member_id bigint NOT NULL,
            authorized_by bigint NOT NULL, authorized_at timestamptz NOT NULL DEFAULT now(),
            approval_reference text NOT NULL CHECK (btrim(approval_reference)<>''),
            FOREIGN KEY(proposal_id,shg_id,member_id)
                REFERENCES public.compensation_member_consents(proposal_id,shg_id,member_id),
            FOREIGN KEY(authorized_by,shg_id) REFERENCES public.users(id,shg_id)
        );

        ALTER TABLE public.recovery_candidates ADD UNIQUE(id,plan_id,shg_id);
        CREATE TABLE public.recovery_execution_evidence (
            plan_id bigint PRIMARY KEY, candidate_id bigint NOT NULL, shg_id bigint NOT NULL,
            approved_by bigint NOT NULL, executed_at timestamptz NOT NULL DEFAULT now(),
            idempotency_key text NOT NULL CHECK(btrim(idempotency_key)<>''),
            verified_fingerprint text NOT NULL CHECK(btrim(verified_fingerprint)<>''),
            confirmation_reference text NOT NULL CHECK(btrim(confirmation_reference)<>''),
            UNIQUE(shg_id,idempotency_key),
            FOREIGN KEY(candidate_id,plan_id,shg_id) REFERENCES public.recovery_candidates(id,plan_id,shg_id),
            FOREIGN KEY(approved_by,shg_id) REFERENCES public.users(id,shg_id)
        );
        CREATE FUNCTION public.yf20_guard_execution_evidence() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
        DECLARE parent public.recovery_plans%ROWTYPE;
        BEGIN
            SELECT * INTO parent FROM public.recovery_plans
            WHERE id=NEW.plan_id AND shg_id=NEW.shg_id FOR UPDATE;
            IF NOT FOUND OR parent.status <> 'open'
                OR NEW.verified_fingerprint IS DISTINCT FROM parent.input_fingerprint
                OR NEW.verified_fingerprint IS DISTINCT FROM public.yf20_recovery_fingerprint(NEW.shg_id,parent.order_id)
                OR NOT EXISTS (SELECT 1 FROM public.recovery_candidates
                    WHERE id=NEW.candidate_id AND plan_id=NEW.plan_id AND shg_id=NEW.shg_id
                    AND feasibility <> 'infeasible') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Recovery evidence requires a current feasible candidate';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER yf20_execution_evidence BEFORE INSERT ON public.recovery_execution_evidence
            FOR EACH ROW EXECUTE FUNCTION public.yf20_guard_execution_evidence();
    """)
    for table in (
        "order_commitment_proofs",
        "compensation_adjustment_authorizations",
        "recovery_execution_evidence",
    ):
        op.execute(f"""
            ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
            REVOKE ALL ON public.{table} FROM PUBLIC, yukti_runtime;
            CREATE TRIGGER yf20_immutable BEFORE UPDATE OR DELETE ON public.{table}
                FOR EACH ROW EXECUTE FUNCTION public.trg_audit_append_only();
        """)


def downgrade():
    raise RuntimeError("Use forward recovery to preserve workflow evidence")
